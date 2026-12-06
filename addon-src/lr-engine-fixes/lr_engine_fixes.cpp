// Engine fixes for Lightning Returns, as a NovaFix add-on. Five of them, each
// one measured in Yusnaan's Reveler's Quarter before it went in:
//
//   Texture streaming: LR streams its art into dynamic DXT textures in the
//   default pool and fills every mip with its own LockRect, and each of those
//   makes the driver wait on the GPU. The game gets a plain default texture
//   instead, its locks land in a system memory twin, and each level goes up
//   with UpdateSurface as it's unlocked (just the rect, if the lock had one).
//   Once every level has gone up once the twin's let go, half a second later,
//   because LR likes to fill a texture and then fill it again straight away.
//
//   Shader cache: the game creates the same bytecode over and over, and every
//   create is a compile. Same bytecode gets the object made the first time.
//   Every new shader also goes into shader-cache.bin, and next launch they're
//   made a few a frame from the boot screens on, so a crowd that walks into
//   view finds its shaders ready.
//
//   Per-frame rewrites: a few one-level dynamic textures (a 256x1 G16R16F
//   lookup at LRFF13.exe+0x63D932 is the one that shows) are locked whole with
//   no flags every frame, which makes the driver wait until the GPU's done with
//   last frame's copy. Rewritten whole means it can say DISCARD and get fresh
//   memory instead.
//
//   Frame pacing: the game's limiter (0x6C3040) waits until last + max(one
//   frame, the time since last rounded up to the next 59.94Hz step), so a 17ms
//   frame gets held to 33ms and a busy street flips between 60 and 30. Late
//   frames go out right away instead, and "last" moves to the newest step
//   that's already passed. The game still steps its clock in whole ticks, so
//   prompts, stamina and everything else timed off it behave exactly as they
//   did. On-time frames don't change.
//
//   GPU overlap: right before the limiter reads the clock, the game spins on an
//   event query until the GPU has finished everything (0x696090), so the CPU
//   and GPU never work at the same time. Its two calls from the limiter go here
//   instead, and wait on the previous frame's query: one frame of overlap,
//   never more, so input feels the same.
//
// Settings live in lr-engine-fixes.ini, read at launch. Savior's Patch reworks
// some of the same spots, so with it installed whatever it has on is left to
// it. The texture and shader fixes work on any build; the limiter and GPU wait
// only on the Steam LRFF13.exe, and anything else gets a line in
// lr-engine-fixes.log and leaves those two alone.

#include <windows.h>
#include <initguid.h>
#include <d3d9.h>

#include <MinHook.h>
#include <io.h>
#include <share.h>

#include <atomic>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace {

std::wstring g_dir;     // ours, not the game's: the ini, log and shader file live beside the .asi
CRITICAL_SECTION g_logLock;

__attribute__((format(ms_printf, 1, 2))) void Log(const char* format, ...);

void Log(const char* format, ...) {
    EnterCriticalSection(&g_logLock);
    FILE* file = nullptr;
    if (_wfopen_s(&file, (g_dir + L"\\lr-engine-fixes.log").c_str(), L"a") == 0 && file) {
        va_list args;
        va_start(args, format);
        vfprintf(file, format, args);
        va_end(args);
        fputc('\n', file);
        fclose(file);
    }
    LeaveCriticalSection(&g_logLock);
}

bool g_streaming = true, g_shaderCache = true, g_rewrites = true, g_pacing = true, g_overlap = true;

std::vector<void*> g_batch;   // queued since the last ApplyHooks

template <typename T>
bool Hook(void* target, void* detour, T* original, const char* name) {
    if (!target) return false;
    MH_STATUS s = MH_CreateHook(target, detour, reinterpret_cast<void**>(original));
    if (s == MH_OK) s = MH_QueueEnableHook(target);
    if (s != MH_OK) Log("couldn't hook %s (%s)", name, MH_StatusToString(s));
    else g_batch.push_back(target);
    return s == MH_OK;
}

// every enable freezes every thread in the game, and on a busy PC that's 60 to
// 100ms a go. So Hook only queues, and each batch goes in under one freeze
bool ApplyHooks(const char* batch) {
    if (g_batch.empty()) return true;
    LARGE_INTEGER a, b, f;
    QueryPerformanceCounter(&a);
    bool ok = MH_ApplyQueued() == MH_OK;
    if (!ok) {
        // ApplyQueued stops at the first one it can't write and leaves it queued,
        // which would sink every batch after this one too. So each goes on its own,
        // and whatever still won't is taken off the queue
        ok = true;
        for (void* t : g_batch) {
            MH_STATUS s = MH_EnableHook(t);
            if (s == MH_OK || s == MH_ERROR_ENABLED) continue;
            Log("couldn't put a %s hook in (%s)", batch, MH_StatusToString(s));
            MH_QueueDisableHook(t);
            ok = false;
        }
    }
    g_batch.clear();
    QueryPerformanceCounter(&b);
    QueryPerformanceFrequency(&f);
    Log("%s hooks %s, %.1fms", batch, ok ? "in" : "only partly in", (b.QuadPart - a.QuadPart) * 1000.0 / f.QuadPart);
    return ok;
}

// the device the game was handed, which with ReShade in front is ReShade's wrapper.
// A texture's own GetDevice hands back the real one underneath, and passing that to
// the hooked methods (which belong to the wrapper) crashes inside ReShade
IDirect3DDevice9* g_device = nullptr;
std::atomic<long> g_frame{0};
std::atomic<DWORD> g_renderThread{0};
bool g_frameTicks = false;   // false until the limiter's call site is ours, see FrameTick

using CreateTexFn = HRESULT(WINAPI*)(IDirect3DDevice9*, UINT, UINT, UINT, DWORD, D3DFORMAT, D3DPOOL,
                                     IDirect3DTexture9**, HANDLE*);
CreateTexFn oCreateTex;
using TexLockFn = HRESULT(WINAPI*)(IDirect3DTexture9*, UINT, D3DLOCKED_RECT*, const RECT*, DWORD);
TexLockFn oTexLock;
using TexUnlockFn = HRESULT(WINAPI*)(IDirect3DTexture9*, UINT);
TexUnlockFn oTexUnlock;
using SurfLockFn = HRESULT(WINAPI*)(IDirect3DSurface9*, D3DLOCKED_RECT*, const RECT*, DWORD);
SurfLockFn oSurfLock;
using SurfUnlockFn = HRESULT(WINAPI*)(IDirect3DSurface9*);
SurfUnlockFn oSurfUnlock;

// both ride on the texture as private data, so they die with it whatever the game does.
// The twin's an IUnknown, which the runtime releases for us
// {604A017D-B3B1-4786-9668-0A0110E1D4EF}
DEFINE_GUID(kTwin, 0x604a017d, 0xb3b1, 0x4786, 0x96, 0x68, 0x0a, 0x01, 0x10, 0xe1, 0xd4, 0xef);
// {182C4217-C221-48E9-8EDB-CED1F3A2779C}
DEFINE_GUID(kTwinState, 0x182c4217, 0xc221, 0x48e9, 0x8e, 0xdb, 0xce, 0xd1, 0xf3, 0xa2, 0x77, 0x9c);

struct TwinState {
    DWORD done;         // a bit per level that's gone up at least once
    DWORD open;         // a bit per level that's locked right now, so its twin can't go
    DWORD levels;
    DWORD rectLevel;    // the level a rect lock is open on, or ~0
    RECT rect;
    long touched;       // frame of the last lock, so a twin only goes once it's quiet
};

struct Retire {
    IDirect3DTexture9* tex;
    long frame;
};
CRITICAL_SECTION g_retireLock;
std::vector<Retire> g_retire;
std::atomic<long> g_staged{0}, g_uploads{0}, g_refills{0};

bool IsDxt(D3DFORMAT f) {
    return f == (D3DFORMAT)MAKEFOURCC('D', 'X', 'T', '1') || f == (D3DFORMAT)MAKEFOURCC('D', 'X', 'T', '3') ||
           f == (D3DFORMAT)MAKEFOURCC('D', 'X', 'T', '5');
}

IDirect3DTexture9* TwinOf(IDirect3DTexture9* tex) {
    IUnknown* unk = nullptr;
    DWORD size = sizeof(unk);
    if (FAILED(tex->GetPrivateData(kTwin, &unk, &size)) || !unk) return nullptr;
    return static_cast<IDirect3DTexture9*>(unk);   // AddRef'd by GetPrivateData
}

bool StateOf(IDirect3DTexture9* tex, TwinState* st) {
    DWORD size = sizeof(*st);
    return SUCCEEDED(tex->GetPrivateData(kTwinState, st, &size));
}

HRESULT WINAPI HkCreateTex(IDirect3DDevice9* d, UINT w, UINT h, UINT lv, DWORD use, D3DFORMAT f, D3DPOOL p,
                           IDirect3DTexture9** out, HANDLE* shared) {
    if (!(g_streaming && p == D3DPOOL_DEFAULT && use == D3DUSAGE_DYNAMIC && IsDxt(f) && !shared && out))
        return oCreateTex(d, w, h, lv, use, f, p, out, shared);
    HRESULT hr = oCreateTex(d, w, h, lv, 0, f, p, out, nullptr);
    if (FAILED(hr) || !*out) return hr;
    IDirect3DTexture9* twin = nullptr;
    DWORD levels = (*out)->GetLevelCount();
    if (FAILED(oCreateTex(d, w, h, levels, 0, f, D3DPOOL_SYSTEMMEM, &twin, nullptr)) || !twin) {
        // no twin, no staging: the game gets exactly what it asked for
        (*out)->Release();
        *out = nullptr;
        return oCreateTex(d, w, h, lv, use, f, p, out, shared);
    }
    // with D3DSPD_IUNKNOWN the data is the interface pointer itself, not its address
    (*out)->SetPrivateData(kTwin, twin, sizeof(IUnknown*), D3DSPD_IUNKNOWN);
    twin->Release();
    TwinState st{0, 0, levels, ~0u, {}, g_frame.load()};
    (*out)->SetPrivateData(kTwinState, &st, sizeof(st), 0);
    g_staged++;
    return hr;
}

IDirect3DTexture9* MakeTwin(IDirect3DTexture9* tex, DWORD levels) {
    D3DSURFACE_DESC desc{};
    IDirect3DTexture9* twin = nullptr;
    tex->GetLevelDesc(0, &desc);
    if (!g_device || FAILED(oCreateTex(g_device, desc.Width, desc.Height, levels, 0, desc.Format,
                                       D3DPOOL_SYSTEMMEM, &twin, nullptr)))
        return nullptr;
    return twin;
}

HRESULT StagedLock(IDirect3DTexture9* tex, UINT lv, D3DLOCKED_RECT* lr, const RECT* r, DWORD flags, TwinState& st) {
    // locked again after its twin went: a refill. A fresh twin starts all dirty, so
    // only the levels this pass actually unlocks go up from it. It's made before
    // taking the lock, since making one isn't quick and other threads wait on it
    IDirect3DTexture9* fresh = nullptr;
    if (IDirect3DTexture9* had = TwinOf(tex)) had->Release();
    else if (!(fresh = MakeTwin(tex, st.levels))) return D3DERR_INVALIDCALL;

    // the twin and the open bit go together under the retire lock, so a retire on
    // another thread can't free the twin between finding it and the game writing to it
    EnterCriticalSection(&g_retireLock);
    StateOf(tex, &st);
    IDirect3DTexture9* twin = TwinOf(tex);
    if (!twin) {
        // retired since the look above, rare enough to make one here
        twin = fresh ? fresh : MakeTwin(tex, st.levels);
        fresh = nullptr;
        if (!twin) {
            LeaveCriticalSection(&g_retireLock);
            return D3DERR_INVALIDCALL;
        }
        tex->SetPrivateData(kTwin, twin, sizeof(IUnknown*), D3DSPD_IUNKNOWN);
        g_refills++;
    }
    if (r) {
        st.rectLevel = lv;
        st.rect = *r;
    } else if (st.rectLevel == lv) {
        st.rectLevel = ~0u;
    }
    st.touched = g_frame.load();
    bool wasOpen = st.open & (1u << lv);
    st.open |= 1u << lv;
    tex->SetPrivateData(kTwinState, &st, sizeof(st), 0);
    LeaveCriticalSection(&g_retireLock);
    // another thread got its refill in first
    if (fresh) fresh->Release();
    // the twin's system memory, nothing to discard or wait on
    HRESULT hr = oTexLock(twin, lv, lr, r, flags & ~(D3DLOCK_DISCARD | D3DLOCK_NOOVERWRITE | D3DLOCK_DONOTWAIT));
    if (FAILED(hr) && !wasOpen) {
        // no unlock is coming for a lock that didn't take, so its bit can't stay
        EnterCriticalSection(&g_retireLock);
        StateOf(tex, &st);
        st.open &= ~(1u << lv);
        tex->SetPrivateData(kTwinState, &st, sizeof(st), 0);
        LeaveCriticalSection(&g_retireLock);
    }
    twin->Release();
    return hr;
}

void QueueRetire(IDirect3DTexture9* tex);

HRESULT StagedUnlock(IDirect3DTexture9* tex, UINT lv, TwinState& st) {
    IDirect3DTexture9* twin = TwinOf(tex);
    if (!twin) return D3DERR_INVALIDCALL;
    HRESULT hr = oTexUnlock(twin, lv);
    IDirect3DSurface9* from = nullptr;
    IDirect3DSurface9* to = nullptr;
    twin->GetSurfaceLevel(lv, &from);
    tex->GetSurfaceLevel(lv, &to);
    if (g_device && from && to) {
        bool part = st.rectLevel == lv;
        POINT at{part ? st.rect.left : 0, part ? st.rect.top : 0};
        g_device->UpdateSurface(from, part ? &st.rect : nullptr, to, part ? &at : nullptr);
        g_uploads++;
    }
    if (from) from->Release();
    if (to) to->Release();
    EnterCriticalSection(&g_retireLock);
    // fresh, since another level may have been locked or unlocked meanwhile
    StateOf(tex, &st);
    if (st.rectLevel == lv) st.rectLevel = ~0u;
    st.done |= 1u << lv;
    st.open &= ~(1u << lv);
    tex->SetPrivateData(kTwinState, &st, sizeof(st), 0);
    DWORD all = st.levels >= 32 ? ~0u : (1u << st.levels) - 1;
    // a level still open on a refill keeps the twin; its own unlock queues it later
    bool finished = (st.done & all) == all && !st.open;
    LeaveCriticalSection(&g_retireLock);
    if (finished) QueueRetire(tex);
    twin->Release();
    return hr;
}

// dropped from the texture under the lock, so no lock can find it after, but
// destroyed after, since tearing down a big twin isn't something to hold others up for
void FreeTwin(IDirect3DTexture9* tex) {
    IDirect3DTexture9* twin = TwinOf(tex);
    tex->FreePrivateData(kTwin);
    LeaveCriticalSection(&g_retireLock);
    if (twin) twin->Release();
    EnterCriticalSection(&g_retireLock);
}

void QueueRetire(IDirect3DTexture9* tex) {
    if (!g_frameTicks) {
        // nothing's counting frames, so no waiting either, but still never under an open lock
        EnterCriticalSection(&g_retireLock);
        TwinState st{};
        if (StateOf(tex, &st) && !st.open) FreeTwin(tex);
        LeaveCriticalSection(&g_retireLock);
        return;
    }
    tex->AddRef();
    EnterCriticalSection(&g_retireLock);
    g_retire.push_back({tex, g_frame.load()});
    LeaveCriticalSection(&g_retireLock);
}

void RetireDue(bool all) {
    std::vector<Retire> due;
    EnterCriticalSection(&g_retireLock);
    size_t keep = 0;
    long now = g_frame.load();
    for (auto& r : g_retire) {
        if (all || now - r.frame >= 30) due.push_back(r);
        else g_retire[keep++] = r;
    }
    g_retire.resize(keep);
    LeaveCriticalSection(&g_retireLock);
    for (auto& r : due) {
        TwinState st{};
        // touched since it was queued means a refill's in flight, and it'll queue itself
        // again. Checked and freed under the lock StagedLock marks a level open under
        EnterCriticalSection(&g_retireLock);
        if (StateOf(r.tex, &st) && st.touched <= r.frame && !st.open) FreeTwin(r.tex);
        LeaveCriticalSection(&g_retireLock);
        r.tex->Release();
    }
}

HRESULT WINAPI HkTexLock(IDirect3DTexture9* tex, UINT lv, D3DLOCKED_RECT* lr, const RECT* r, DWORD flags) {
    TwinState st{};
    if (g_streaming && StateOf(tex, &st)) return StagedLock(tex, lv, lr, r, flags, st);
    if (g_rewrites && !r && GetCurrentThreadId() == g_renderThread.load() &&
        !(flags & (D3DLOCK_READONLY | D3DLOCK_NOOVERWRITE | D3DLOCK_DISCARD)) && tex->GetLevelCount() == 1) {
        D3DSURFACE_DESC desc{};
        if (SUCCEEDED(tex->GetLevelDesc(lv, &desc)) && (desc.Usage & D3DUSAGE_DYNAMIC)) flags |= D3DLOCK_DISCARD;
    }
    return oTexLock(tex, lv, lr, r, flags);
}

HRESULT WINAPI HkTexUnlock(IDirect3DTexture9* tex, UINT lv) {
    TwinState st{};
    if (!g_streaming || !StateOf(tex, &st)) return oTexUnlock(tex, lv);
    return StagedUnlock(tex, lv, st);
}

// some fills go through a level's surface instead of the texture. A staged
// texture's surfaces can't be locked any more, so those go to the twin too
bool StagedOwner(IDirect3DSurface9* s, IDirect3DTexture9** tex, UINT* lv, TwinState* st) {
    if (!g_streaming) return false;
    IDirect3DTexture9* t = nullptr;
    if (FAILED(s->GetContainer(IID_IDirect3DTexture9, (void**)&t)) || !t) return false;
    if (StateOf(t, st)) {
        for (UINT i = 0; i < st->levels; i++) {
            IDirect3DSurface9* level = nullptr;
            if (FAILED(t->GetSurfaceLevel(i, &level)) || !level) continue;
            bool same = level == s;
            level->Release();
            if (same) {
                *tex = t;
                *lv = i;
                return true;
            }
        }
    }
    t->Release();
    return false;
}

HRESULT WINAPI HkSurfLock(IDirect3DSurface9* s, D3DLOCKED_RECT* lr, const RECT* r, DWORD flags) {
    IDirect3DTexture9* tex = nullptr;
    UINT lv = 0;
    TwinState st{};
    if (!StagedOwner(s, &tex, &lv, &st)) return oSurfLock(s, lr, r, flags);
    HRESULT hr = StagedLock(tex, lv, lr, r, flags, st);
    tex->Release();
    return hr;
}

HRESULT WINAPI HkSurfUnlock(IDirect3DSurface9* s) {
    IDirect3DTexture9* tex = nullptr;
    UINT lv = 0;
    TwinState st{};
    if (!StagedOwner(s, &tex, &lv, &st)) return oSurfUnlock(s);
    HRESULT hr = StagedUnlock(tex, lv, st);
    tex->Release();
    return hr;
}

// shaders can't change once made, so one per bytecode is all the game ever needs.
// We hold a reference to each for the life of the process; they're small
using CreateVsFn = HRESULT(WINAPI*)(IDirect3DDevice9*, const DWORD*, IDirect3DVertexShader9**);
CreateVsFn oCreateVs;
using CreatePsFn = HRESULT(WINAPI*)(IDirect3DDevice9*, const DWORD*, IDirect3DPixelShader9**);
CreatePsFn oCreatePs;
CRITICAL_SECTION g_shaderLock;
std::unordered_map<unsigned long long, IUnknown*> g_vsCache, g_psCache;
std::atomic<long> g_shaderHits{0}, g_shaderNew{0};

constexpr DWORD kShaderEnd = 0x0000FFFF;   // D3DSIO_END
constexpr DWORD kMaxShaderDwords = 1u << 20;

// FNV-1a over the whole token stream, never reading past limit. From shader model 2
// on, an instruction token says how many operand tokens follow it, and a comment
// says how long it is, so a constant or a comment that happens to read as the end
// token gets stepped over instead of cutting the shader short. Older shaders only
// size their comments and def (opcode 0x51, always five more), and an operand has
// its top bit set, so it's never mistaken for a comment. Length 0 means no end token
// turned up, and that shader isn't one to cache
unsigned long long HashCode(const DWORD* code, DWORD* length, DWORD limit = kMaxShaderDwords) {
    unsigned long long h = 1469598103934665603ull;
    bool sized = limit && ((code[0] >> 8) & 0xFF) >= 2;
    bool ended = false;
    DWORD n = 0;
    while (n < limit) {
        DWORD token = code[n++];
        h = (h ^ token) * 1099511628211ull;
        if (token == kShaderEnd) {
            ended = true;
            break;
        }
        if (n == 1) continue;   // the version token
        DWORD skip = (token & 0x8000FFFF) == 0xFFFE ? (token >> 16) & 0x7FFF
                   : sized                          ? (token >> 24) & 0xF
                   : (token & 0xFFFF) == 0x51       ? 5
                                                    : 0;
        for (; skip && n < limit; skip--) h = (h ^ code[n++]) * 1099511628211ull;
    }
    if (length) *length = ended ? n : 0;
    return h;
}

// records are a tag ('V' or 'P'), the length in DWORDs, then the bytecode. One
// writer at a time: two appends interleaving tear a record, and the read stops at
// the first torn one, so everything after it would be lost
CRITICAL_SECTION g_saveLock;
FILE* g_saveFile = nullptr;
long g_cacheEnd = -1;   // where the last whole record ends, as LoadWarm read it

void SaveShader(char tag, const DWORD* code, DWORD n) {
    EnterCriticalSection(&g_saveLock);
    // open for the whole session: a first run writes thousands of these during area
    // loads, and every close is another chance for a virus scanner to go through it
    if (!g_saveFile) {
        g_saveFile = _wfsopen((g_dir + L"\\shader-cache.bin").c_str(), L"ab", _SH_DENYNO);
        // a launch that died mid-record leaves a torn tail, and the read stops there,
        // so anything added after it would never load again
        if (g_saveFile && g_cacheEnd >= 0 && _filelength(_fileno(g_saveFile)) > g_cacheEnd)
            _chsize(_fileno(g_saveFile), g_cacheEnd);
    }
    if (g_saveFile) {
        fputc(tag, g_saveFile);
        fwrite(&n, sizeof(n), 1, g_saveFile);
        fwrite(code, sizeof(DWORD), n, g_saveFile);
        fflush(g_saveFile);
    }
    LeaveCriticalSection(&g_saveLock);
}

// what's already in shader-cache.bin, so a shader the game asks for before the
// warm-up gets to it isn't written a second time
std::unordered_set<unsigned long long> g_vsOnFile, g_psOnFile;

template <typename Shader, typename CreateFn>
HRESULT Cached(std::unordered_map<unsigned long long, IUnknown*>& cache, char tag, CreateFn create,
               IDirect3DDevice9* d, const DWORD* code, Shader** out) {
    if (!g_shaderCache || !code || !out) return create(d, code, out);
    DWORD n = 0;
    unsigned long long h = HashCode(code, &n);
    if (!n) return create(d, code, out);
    EnterCriticalSection(&g_shaderLock);
    auto it = cache.find(h);
    if (it != cache.end()) {
        it->second->AddRef();
        *out = static_cast<Shader*>(it->second);
        LeaveCriticalSection(&g_shaderLock);
        g_shaderHits++;
        return D3D_OK;
    }
    LeaveCriticalSection(&g_shaderLock);
    HRESULT hr = create(d, code, out);
    if (SUCCEEDED(hr) && *out) {
        EnterCriticalSection(&g_shaderLock);
        // two threads can race to make the same one; the first in keeps its spot
        bool fresh = cache.emplace(h, *out).second;
        if (fresh) (*out)->AddRef();
        bool toFile = fresh && (tag == 'V' ? g_vsOnFile : g_psOnFile).insert(h).second;
        LeaveCriticalSection(&g_shaderLock);
        if (toFile) SaveShader(tag, code, n);
        if (fresh) g_shaderNew++;
    }
    return hr;
}

HRESULT WINAPI HkCreateVs(IDirect3DDevice9* d, const DWORD* code, IDirect3DVertexShader9** out) {
    return Cached(g_vsCache, 'V', oCreateVs, d, code, out);
}

HRESULT WINAPI HkCreatePs(IDirect3DDevice9* d, const DWORD* code, IDirect3DPixelShader9** out) {
    return Cached(g_psCache, 'P', oCreatePs, d, code, out);
}

// the shaders from earlier runs, made a few a frame instead of all before the first
// one. Making them up front cost a black screen as long as the cache was big (about
// 6s for a whole playthrough's worth); spread out, it happens behind the logos and
// the title screen, in the order the game first asked for them
struct Pending {
    char tag;
    size_t at;   // into g_warmCode
    DWORD n;
    unsigned long long hash;
};
std::vector<DWORD> g_warmCode;
std::vector<Pending> g_warm;
size_t g_warmNext = 0;
long g_warmMade = 0, g_warmFrames = 0;
DWORD g_warmStart = 0;
LARGE_INTEGER g_qpf{};

// how long a frame can spend on it. A shader's about a millisecond and a half to
// make, and one only starts if the last one's time still fits, so this is two a
// frame: a whole playthrough's cache in about half a minute, well inside a frame at 60
constexpr double kWarmBudgetMs = 3.0;

// a torn record (the game closed mid-write) or a file from something else stops the
// read there; what came before it still counts. Just reading, no shaders made yet
void LoadWarm() {
    FILE* f = nullptr;
    if (_wfopen_s(&f, (g_dir + L"\\shader-cache.bin").c_str(), L"rb") != 0 || !f) return;
    g_cacheEnd = 0;
    // a 32-bit process, so no doubling past the file's own size
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (size > 0) g_warmCode.reserve((size_t)size / sizeof(DWORD));
    std::vector<DWORD> code;
    int tag;
    while ((tag = fgetc(f)) == 'V' || tag == 'P') {
        DWORD n = 0;
        if (fread(&n, sizeof(n), 1, f) != 1 || n == 0 || n > kMaxShaderDwords) break;
        code.resize(n);
        if (fread(code.data(), sizeof(DWORD), n, f) != n || code[n - 1] != kShaderEnd) break;
        g_cacheEnd = ftell(f);
        DWORD length = 0;
        unsigned long long h = HashCode(code.data(), &length, n);
        // the record's whole, it's the shader in it that's off, so only that one's skipped
        if (length != n) continue;
        // no lock: the game doesn't have the device yet, so nothing else is in here
        if (!(tag == 'V' ? g_vsOnFile : g_psOnFile).insert(h).second) continue;
        g_warm.push_back({(char)tag, g_warmCode.size(), n, h});
        g_warmCode.insert(g_warmCode.end(), code.begin(), code.end());
    }
    fclose(f);
    QueryPerformanceFrequency(&g_qpf);
    g_warmStart = GetTickCount();
    if (!g_warm.empty()) Log("shader cache: %lu shaders from shader-cache.bin to make", (unsigned long)g_warm.size());
}

// render thread only: g_warm and g_warmNext have no lock of their own
void WarmSome(IDirect3DDevice9* dev, double budgetMs) {
    if (g_warmNext >= g_warm.size()) return;
    g_warmFrames++;
    // a shader only starts if the last one's time still fits, so a frame stays
    // near the budget instead of going one whole shader over it
    double spent = 0, last = 0;
    while (g_warmNext < g_warm.size() && spent + last < budgetMs) {
        const Pending& p = g_warm[g_warmNext++];
        auto& cache = p.tag == 'V' ? g_vsCache : g_psCache;
        EnterCriticalSection(&g_shaderLock);
        bool have = cache.count(p.hash) != 0;
        LeaveCriticalSection(&g_shaderLock);
        // the game got to it first
        if (have) continue;
        LARGE_INTEGER t0, t;
        QueryPerformanceCounter(&t0);
        IUnknown* s = nullptr;
        const DWORD* code = g_warmCode.data() + p.at;
        HRESULT hr = p.tag == 'V' ? oCreateVs(dev, code, (IDirect3DVertexShader9**)&s)
                                  : oCreatePs(dev, code, (IDirect3DPixelShader9**)&s);
        QueryPerformanceCounter(&t);
        last = (double)(t.QuadPart - t0.QuadPart) * 1000.0 / (double)g_qpf.QuadPart;
        spent += last;
        if (FAILED(hr) || !s) continue;
        EnterCriticalSection(&g_shaderLock);
        bool fresh = cache.emplace(p.hash, s).second;
        LeaveCriticalSection(&g_shaderLock);
        if (fresh) g_warmMade++;
        else s->Release();
    }
    if (g_warmNext >= g_warm.size()) {
        Log("shader cache: made %ld from shader-cache.bin over %ld frame%s, done %lums after the device", g_warmMade,
            g_warmFrames, g_warmFrames == 1 ? "" : "s", GetTickCount() - g_warmStart);
        // the bytecode's only needed until it's made
        std::vector<DWORD>().swap(g_warmCode);
        std::vector<Pending>().swap(g_warm);
        g_warmNext = 0;
    }
}

// LRFF13.exe, Steam 2021 build. RVAs; the image moves with ASLR
constexpr DWORD kPickRva = 0x6C3165;        // cmp edx,[ebp-14h] / ja: the limiter's max(), first half
constexpr DWORD kPickBackRva = 0x6C3179;    // where it adds the step to last
constexpr unsigned char kPickHead[] = {0x3B, 0x55, 0xEC, 0x77, 0x0C, 0x72, 0x05, 0x3B, 0x45, 0xE8, 0x73, 0x05,
                                       0x8D, 0x55, 0xE8, 0xEB, 0x03, 0x8D, 0x55, 0xD8, 0x8B, 0x4D, 0xE0};
constexpr DWORD kTickVarRva = 0x4D15570;    // the limiter's QPC ticks per 59.94Hz step
constexpr DWORD kTickStoreRva = 0x6C30B0;   // mov [tick], eax, where it's set
constexpr DWORD kGpuWaitRva = 0x696090;
constexpr DWORD kGpuWaitCalls[] = {0x6C30D7, 0x6C3240};   // the limiter's two paths

unsigned char* g_base = nullptr;

bool Matches(DWORD rva, const unsigned char* bytes, size_t n) {
    auto* dos = reinterpret_cast<IMAGE_DOS_HEADER*>(g_base);
    auto* nt = reinterpret_cast<IMAGE_NT_HEADERS*>(g_base + dos->e_lfanew);
    return rva + n <= nt->OptionalHeader.SizeOfImage && memcmp(g_base + rva, bytes, n) == 0;
}

void WriteCode(unsigned char* at, const unsigned char* bytes, size_t n) {
    DWORD old;
    VirtualProtect(at, n, PAGE_EXECUTE_READWRITE, &old);
    memcpy(at, bytes, n);
    VirtualProtect(at, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, n);
}

void WriteRel32(unsigned char* at, unsigned char op, const void* to) {
    unsigned char code[5] = {op};
    int32_t rel = (int32_t)((const unsigned char*)to - (at + 5));
    memcpy(code + 1, &rel, 4);
    WriteCode(at, code, 5);
}

long long* g_tick = nullptr;
std::atomic<long> g_carried{0};

// called from the stub with the limiter's frame pointer. Its locals: ebp-10h now,
// ebp-18h one frame, ebp-20h last, ebp-28h the elapsed time rounded up. Whatever's
// left in ebp-28h is what the game adds to last
extern "C" void PickStep(char* frame) {
    long long now = *(long long*)(frame - 0x10);
    long long frameLen = *(long long*)(frame - 0x18);
    long long last = *(long long*)(frame - 0x20);
    long long& step = *(long long*)(frame - 0x28);
    long long tick = *g_tick;
    if (tick <= 0 || now - last <= frameLen) {
        // on time: exactly what the game would have picked
        if (step < frameLen) step = frameLen;
        return;
    }
    // late: round down instead of up, so the deadline's already behind us and the
    // leftover (under a tick) carries into the next frame
    long long down = (now - last) / tick * tick;
    step = down < frameLen ? frameLen : down;
    g_carried++;
}

extern "C" {
void* g_pickBack = nullptr;
void PickStepStub();
}
asm(R"(
    .intel_syntax noprefix
    .globl _PickStepStub
_PickStepStub:
    pushad
    push ebp
    call _PickStep
    add esp, 4
    popad
    lea edx, [ebp-0x28]
    jmp dword ptr [_g_pickBack]
    .att_syntax prefix
)");

// the overlap's queries. Event queries are per device and go on a reset
IDirect3DQuery9* g_wait[2] = {};
bool g_issued[2] = {};
int g_waitCur = 0;
bool g_overlapBroken = false;
using GpuWaitFn = void(__cdecl*)();
GpuWaitFn g_gameGpuWait = nullptr;

void ReleaseWaits() {
    for (int i = 0; i < 2; i++) {
        if (g_wait[i]) g_wait[i]->Release();
        g_wait[i] = nullptr;
        g_issued[i] = false;
    }
}

bool OverlappedWait() {
    if (!g_device || g_overlapBroken) return false;
    for (auto& q : g_wait) {
        if (!q && FAILED(g_device->CreateQuery(D3DQUERYTYPE_EVENT, &q))) {
            Log("gpu overlap: couldn't make an event query, back to the game's own wait");
            ReleaseWaits();
            g_overlapBroken = true;
            return false;
        }
    }
    int prev = g_waitCur ^ 1;
    g_wait[g_waitCur]->Issue(D3DISSUE_END);
    g_issued[g_waitCur] = true;
    if (g_issued[prev]) {
        // anything but S_FALSE (done, or the device went away) ends it, same as the game
        while (g_wait[prev]->GetData(nullptr, 0, D3DGETDATA_FLUSH) == S_FALSE) Sleep(0);
    }
    g_waitCur = prev;
    return true;
}

// once a frame, on the render thread, from inside the limiter where the game's own
// GPU wait used to be called
void __cdecl FrameTick() {
    long frame = ++g_frame;
    g_renderThread = GetCurrentThreadId();
    if (g_streaming) RetireDue(false);
    // a frame that just missed its step has no slack to lend. Counted against the
    // game's own frame length, so a state that runs at 30 on purpose isn't late
    static long carriedSeen = 0;
    long carried = g_carried.load();
    if (g_shaderCache && g_device && carried == carriedSeen) WarmSome(g_device, kWarmBudgetMs);
    carriedSeen = carried;
    // a minute at 60, for anyone reading the log after a bad run
    if (frame % 3600 == 0)
        Log("frame %ld: %ld textures streamed, %ld level uploads, %ld refills; shaders %ld made, %ld served "
            "from the cache, %lu of %lu cached ones still to make; %ld late frames carried",
            frame, g_staged.load(), g_uploads.load(), g_refills.load(), g_shaderNew.load(), g_shaderHits.load(),
            (unsigned long)(g_warm.size() - g_warmNext), (unsigned long)g_warm.size(), g_carried.load());
    if (!(g_overlap && OverlappedWait())) g_gameGpuWait();
}

void PatchLimiter() {
    g_base = reinterpret_cast<unsigned char*>(GetModuleHandleW(nullptr));
    g_gameGpuWait = reinterpret_cast<GpuWaitFn>(g_base + kGpuWaitRva);
    bool calls = true;
    for (DWORD rva : kGpuWaitCalls) {
        unsigned char call[5] = {0xE8};
        int32_t rel = (int32_t)(kGpuWaitRva - (rva + 5));
        memcpy(call + 1, &rel, 4);
        calls = calls && Matches(rva, call, 5);
    }
    // the store tells us the tick variable's where we think, before we lean on it
    unsigned char store[5] = {0xA3};
    uint32_t tickAddr = (uint32_t)(uintptr_t)(g_base + kTickVarRva);
    memcpy(store + 1, &tickAddr, 4);
    bool pick = Matches(kPickRva, kPickHead, sizeof kPickHead) && Matches(kTickStoreRva, store, 5);

    if ((g_pacing || g_overlap || g_streaming) && !calls)
        Log("this LRFF13.exe isn't the Steam build these were made for (the limiter's GPU wait doesn't "
            "match), so frame pacing and GPU overlap are staying off");
    if (calls && (g_overlap || g_streaming || g_rewrites || g_shaderCache)) {
        for (DWORD rva : kGpuWaitCalls) WriteRel32(g_base + rva, 0xE8, (void*)&FrameTick);
        g_frameTicks = true;
    }
    if (!calls) g_overlap = false;

    if (g_pacing && calls && pick) {
        g_tick = reinterpret_cast<long long*>(g_base + kTickVarRva);
        g_pickBack = g_base + kPickBackRva;
        WriteRel32(g_base + kPickRva, 0xE9, (void*)&PickStepStub);
    } else if (g_pacing) {
        if (calls) Log("the frame limiter doesn't match the Steam build, frame pacing is staying off");
        g_pacing = false;
    }
}

using ResetFn = HRESULT(WINAPI*)(IDirect3DDevice9*, D3DPRESENT_PARAMETERS*);
ResetFn oReset;
using ResetExFn = HRESULT(WINAPI*)(IDirect3DDevice9Ex*, D3DPRESENT_PARAMETERS*, D3DDISPLAYMODEEX*);
ResetExFn oResetEx;

// default pool textures have to be gone before a plain Reset will go through, and
// the retire list holds references to some
HRESULT WINAPI HkReset(IDirect3DDevice9* d, D3DPRESENT_PARAMETERS* pp) {
    ReleaseWaits();
    RetireDue(true);
    return oReset(d, pp);
}

HRESULT WINAPI HkResetEx(IDirect3DDevice9Ex* d, D3DPRESENT_PARAMETERS* pp, D3DDISPLAYMODEEX* m) {
    ReleaseWaits();
    RetireDue(true);
    return oResetEx(d, pp, m);
}

bool g_deviceDone = false;

void SetupDevice(IDirect3DDevice9* dev) {
    if (g_deviceDone) return;
    g_deviceDone = true;
    g_device = dev;
    void** vt = *(void***)dev;
    if (g_streaming) {
        bool ok = Hook(vt[23], (void*)HkCreateTex, &oCreateTex, "CreateTexture");
        // a throwaway texture to find the lock functions every texture shares
        IDirect3DTexture9* tex = nullptr;
        IDirect3DSurface9* surf = nullptr;
        if (ok && SUCCEEDED(oCreateTex(dev, 4, 4, 1, 0, D3DFMT_A8R8G8B8, D3DPOOL_SYSTEMMEM, &tex, nullptr)) && tex &&
            SUCCEEDED(tex->GetSurfaceLevel(0, &surf)) && surf) {
            ok = Hook((*(void***)tex)[19], (void*)HkTexLock, &oTexLock, "Texture::LockRect") &&
                 Hook((*(void***)tex)[20], (void*)HkTexUnlock, &oTexUnlock, "Texture::UnlockRect") &&
                 Hook((*(void***)surf)[13], (void*)HkSurfLock, &oSurfLock, "Surface::LockRect") &&
                 Hook((*(void***)surf)[14], (void*)HkSurfUnlock, &oSurfUnlock, "Surface::UnlockRect");
        } else {
            ok = false;
        }
        if (surf) surf->Release();
        if (tex) tex->Release();
        if (!ok) {
            // half of this is worse than none: a staged texture whose unlock isn't
            // ours never goes up
            g_streaming = false;
            g_rewrites = false;
            Log("couldn't hook texture locks, texture streaming is off");
        }
    }
    if (g_rewrites && !oTexLock) {
        IDirect3DTexture9* tex = nullptr;
        if (SUCCEEDED(dev->CreateTexture(4, 4, 1, 0, D3DFMT_A8R8G8B8, D3DPOOL_SYSTEMMEM, &tex, nullptr)) && tex) {
            if (!Hook((*(void***)tex)[19], (void*)HkTexLock, &oTexLock, "Texture::LockRect")) g_rewrites = false;
            if (!Hook((*(void***)tex)[20], (void*)HkTexUnlock, &oTexUnlock, "Texture::UnlockRect")) g_rewrites = false;
            tex->Release();
        }
    }
    if (g_shaderCache) {
        g_shaderCache = Hook(vt[91], (void*)HkCreateVs, &oCreateVs, "CreateVertexShader") &&
                        Hook(vt[106], (void*)HkCreatePs, &oCreatePs, "CreatePixelShader");
    }
    // the retire list holds default pool textures and the overlap holds a query,
    // and both have to let go before a Reset or the Reset fails
    bool reset = Hook(vt[16], (void*)HkReset, &oReset, "Reset");
    IDirect3DDevice9Ex* ex = nullptr;
    if (SUCCEEDED(dev->QueryInterface(IID_IDirect3DDevice9Ex, (void**)&ex)) && ex) {
        reset &= Hook(vt[132], (void*)HkResetEx, &oResetEx, "ResetEx");
        ex->Release();
    }
    if (!reset) g_streaming = g_overlap = false;
    if (!ApplyHooks("device")) {
        // MinHook stops at the first one that fails, so which features are whole is
        // anyone's guess. Every detour passes straight through with its flag off
        g_streaming = g_rewrites = g_shaderCache = false;
        // the Reset hook that lets go of the overlap's queries may be one that's out
        g_overlap = false;
    }
    if (g_shaderCache) LoadWarm();
    PatchLimiter();
    // nothing ticking frames means nowhere to spread it, so it's all up front as before
    if (g_shaderCache && !g_frameTicks) WarmSome(dev, 1e12);
    Log("on: texture streaming %d, shader cache %d, per-frame rewrites %d, frame pacing %d, gpu overlap %d",
        g_streaming, g_shaderCache, g_rewrites, g_pacing, g_overlap);
}

using CreateDeviceFn = HRESULT(WINAPI*)(IDirect3D9*, UINT, D3DDEVTYPE, HWND, DWORD, D3DPRESENT_PARAMETERS*,
                                        IDirect3DDevice9**);
CreateDeviceFn oCreateDevice;
HRESULT WINAPI HkCreateDevice(IDirect3D9* d3d, UINT a, D3DDEVTYPE t, HWND w, DWORD f, D3DPRESENT_PARAMETERS* pp,
                              IDirect3DDevice9** out) {
    HRESULT hr = oCreateDevice(d3d, a, t, w, f, pp, out);
    if (SUCCEEDED(hr) && out && *out) SetupDevice(*out);
    return hr;
}

using CreateDeviceExFn = HRESULT(WINAPI*)(IDirect3D9Ex*, UINT, D3DDEVTYPE, HWND, DWORD, D3DPRESENT_PARAMETERS*,
                                          D3DDISPLAYMODEEX*, IDirect3DDevice9Ex**);
CreateDeviceExFn oCreateDeviceEx;
HRESULT WINAPI HkCreateDeviceEx(IDirect3D9Ex* d3d, UINT a, D3DDEVTYPE t, HWND w, DWORD f, D3DPRESENT_PARAMETERS* pp,
                                D3DDISPLAYMODEEX* m, IDirect3DDevice9Ex** out) {
    HRESULT hr = oCreateDeviceEx(d3d, a, t, w, f, pp, m, out);
    if (SUCCEEDED(hr) && out && *out) SetupDevice(*out);
    return hr;
}

using Create9Fn = IDirect3D9*(WINAPI*)(UINT);
Create9Fn oCreate9;
IDirect3D9* WINAPI HkCreate9(UINT sdk) {
    IDirect3D9* d3d = oCreate9(sdk);
    if (d3d && !oCreateDevice && Hook((*(void***)d3d)[16], (void*)HkCreateDevice, &oCreateDevice, "CreateDevice"))
        ApplyHooks("factory");
    return d3d;
}

using Create9ExFn = HRESULT(WINAPI*)(UINT, IDirect3D9Ex**);
Create9ExFn oCreate9Ex;
HRESULT WINAPI HkCreate9Ex(UINT sdk, IDirect3D9Ex** out) {
    HRESULT hr = oCreate9Ex(sdk, out);
    if (SUCCEEDED(hr) && out && *out) {
        void** vt = *(void***)*out;
        if (!oCreateDevice) Hook(vt[16], (void*)HkCreateDevice, &oCreateDevice, "CreateDevice");
        if (!oCreateDeviceEx) Hook(vt[20], (void*)HkCreateDeviceEx, &oCreateDeviceEx, "CreateDeviceEx");
        ApplyHooks("factory");
    }
    return hr;
}

// a dinput8.dll beside the exe is only Savior's if it names its own ini: LayeredFS
// and ASI loaders are dinput8.dll too. One that's there but can't be read counts as
// Savior's, since standing aside for nothing is the cheap mistake
bool IsSaviors(const std::wstring& dll) {
    if (GetFileAttributesW(dll.c_str()) == INVALID_FILE_ATTRIBUTES) return false;
    FILE* f = nullptr;
    if (_wfopen_s(&f, dll.c_str(), L"rb") != 0 || !f) return true;
    static const char kName[] = "SaviorsPatch.ini";
    const size_t n = sizeof kName - 1;
    // static, since this can run in DllMain on whichever thread loads add-ons
    static char buf[8192 + n];
    size_t kept = 0, got;
    bool found = false;
    while (!found && (got = fread(buf + kept, 1, sizeof buf - kept, f)) > 0) {
        size_t have = kept + got;
        for (size_t i = 0; i + n <= have && !found; i++) found = memcmp(buf + i, kName, n) == 0;
        // the tail carries over so a name split across two reads still matches
        kept = have < n - 1 ? have : n - 1;
        memmove(buf, buf + have - kept, kept);
    }
    fclose(f);
    return found;
}

// Whatever Savior's Patch has on in the same spots is left to it: two mods redoing
// the same texture upload is how a crash happens. A key it doesn't write counts as
// on, and so does every key when its ini isn't there yet, since it fills in its own
// defaults on first boot
void StandAsideForSaviors() {
    wchar_t exe[MAX_PATH]{};
    GetModuleFileNameW(nullptr, exe, MAX_PATH);
    std::wstring dir = exe;
    dir.resize(dir.find_last_of(L"\\/"));
    if (!IsSaviors(dir + L"\\dinput8.dll")) return;
    std::wstring ini = dir + L"\\SaviorsPatch.ini";
    if (GetFileAttributesW(ini.c_str()) == INVALID_FILE_ATTRIBUTES)
        Log("Savior's Patch is in but hasn't written its ini yet, so all of it counts as on");
    // its ini has no sections, which the profile API can't read, so it's plain key=value lines
    auto on = [&](const char* key) {
        char value = 0;
        FILE* f = nullptr;
        if (_wfopen_s(&f, ini.c_str(), L"r") == 0 && f) {
            char line[256];
            size_t n = strlen(key);
            while (fgets(line, sizeof line, f)) {
                if (strncmp(line, key, n) == 0 && line[n] == '=') {
                    value = line[n + 1];
                    break;
                }
            }
            fclose(f);
        }
        return value != '0';
    };
    struct {
        bool* ours;
        const char* theirs;
        const char* name;
    } overlap[] = {
        {&g_streaming, "StagingUpload", "texture streaming"},
        {&g_rewrites, "DiscardFix", "per-frame rewrites"},
        {&g_shaderCache, "ShaderThrottle", "shader cache"},
        {&g_pacing, "UnlockFramerate", "frame pacing"},
        {&g_overlap, "GpuSyncSkip", "gpu overlap"},
    };
    for (auto& o : overlap) {
        if (*o.ours && on(o.theirs)) {
            *o.ours = false;
            Log("Savior's Patch is in with %s on, so %s is left to it", o.theirs, o.name);
        }
    }
}

void ReadSettings() {
    std::wstring ini = g_dir + L"\\lr-engine-fixes.ini";
    auto get = [&](const wchar_t* key) { return GetPrivateProfileIntW(L"Fixes", key, 1, ini.c_str()) != 0; };
    g_streaming = get(L"TextureStreaming");
    g_shaderCache = get(L"ShaderCache");
    g_rewrites = get(L"PerFrameRewrites");
    g_pacing = get(L"FramePacing");
    g_overlap = get(L"GpuOverlap");
}

}  // namespace

BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID) {
    if (reason != DLL_PROCESS_ATTACH) return TRUE;
    DisableThreadLibraryCalls(module);
    wchar_t path[MAX_PATH]{};
    GetModuleFileNameW(module, path, MAX_PATH);
    g_dir = path;
    g_dir.resize(g_dir.find_last_of(L"\\/"));
    InitializeCriticalSection(&g_logLock);
    InitializeCriticalSection(&g_retireLock);
    InitializeCriticalSection(&g_shaderLock);
    InitializeCriticalSection(&g_saveLock);
    // a fresh log each launch, so it's only ever about the run you just had
    DeleteFileW((g_dir + L"\\lr-engine-fixes.log").c_str());
    Log("lr_engine_fixes 1.0, pid %lu", GetCurrentProcessId());
    ReadSettings();
    StandAsideForSaviors();
    // hooked here rather than on a thread: the game makes its device right after
    // add-ons load, and a thread can lose that race
    MH_Initialize();
    HMODULE d3d9 = GetModuleHandleW(L"d3d9.dll");
    bool plain = d3d9 && Hook((void*)GetProcAddress(d3d9, "Direct3DCreate9"), (void*)HkCreate9, &oCreate9,
                              "Direct3DCreate9");
    bool ex = d3d9 && Hook((void*)GetProcAddress(d3d9, "Direct3DCreate9Ex"), (void*)HkCreate9Ex, &oCreate9Ex,
                           "Direct3DCreate9Ex");
    if (plain || ex) ApplyHooks("d3d9");
    if (!plain && !ex) Log("couldn't reach d3d9, everything's off this run");
    return TRUE;
}
