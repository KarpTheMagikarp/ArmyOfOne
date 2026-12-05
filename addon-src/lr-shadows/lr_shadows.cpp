// Sharper, steadier sun shadows for Lightning Returns, as a NovaFix add-on.
//
// The game draws two 1024x1024 R32F cascades, near to 10m and far to 80m, and
// StretchRects them into one 1024x2048 atlas that its own shadow filter reads.
// Its filter is fine. What it filters isn't: small maps, a near cascade that
// stops at 10m, and a warped fit refitted every frame so detail swims as you walk.
//
// So the game keeps drawing its shadows its way, from better maps:
// - the maps are made bigger (MapSize), with the atlas copy's rects scaled to match
// - the near cascade reaches further (SplitScale times the area's split)
// - the cascades use the stable fit the game ships and never turns on (StableMaps)

#include <windows.h>
#include <initguid.h>
#include <d3d9.h>
#include <algorithm>

#include <MinHook.h>

#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

namespace {

std::wstring g_dir;

void Log(const char* format, ...) {
    FILE* file = nullptr;
    if (_wfopen_s(&file, (g_dir + L"\\lr-shadows.log").c_str(), L"a") != 0 || !file) return;
    va_list args;
    va_start(args, format);
    vfprintf(file, format, args);
    va_end(args);
    fputc('\n', file);
    fclose(file);
}

struct Settings {
    bool enabled = true;
    int mapSize = 2048;
    // how much further out the near map should reach than the area asks for
    float splitScale = 2;
    // the game's own stable cascade fit instead of its warped one, see HkSetFit
    bool stableMaps = true;
    int toggleKey = VK_F9;
};
Settings g_set;
FILETIME g_iniStamp{};
bool g_deviceDone = false;

float IniFloat(const std::wstring& ini, const wchar_t* key, float fallback) {
    wchar_t buf[32];
    GetPrivateProfileStringW(L"Shadows", key, L"", buf, 32, ini.c_str());
    return *buf ? (float)_wtof(buf) : fallback;
}

void LoadSettings() {
    std::wstring ini = g_dir + L"\\lr-shadows.ini";
    Settings s;
    s.enabled = GetPrivateProfileIntW(L"Shadows", L"Enabled", 1, ini.c_str()) != 0;
    s.mapSize = GetPrivateProfileIntW(L"Shadows", L"MapSize", s.mapSize, ini.c_str());
    if (s.mapSize != 1024 && s.mapSize != 2048 && s.mapSize != 4096) s.mapSize = 2048;
    s.splitScale = std::clamp(IniFloat(ini, L"SplitScale", s.splitScale), 1.0f, 4.0f);
    s.stableMaps = IniFloat(ini, L"StableMaps", s.stableMaps ? 1.0f : 0.0f) != 0;
    s.toggleKey = GetPrivateProfileIntW(L"Shadows", L"ToggleKey", s.toggleKey, ini.c_str());
    // the map size only counts at device creation; everything else is live
    if (g_deviceDone) s.mapSize = g_set.mapSize;
    g_set = s;
    Log("settings: on %d, maps %d, split x%.2f, stable maps %d", s.enabled, s.mapSize, s.splitScale, s.stableMaps);
}

template <typename T>
bool Hook(void* target, void* detour, T* original, const char* name) {
    if (!target) return false;
    MH_STATUS s = MH_CreateHook(target, detour, reinterpret_cast<void**>(original));
    if (s == MH_OK) s = MH_EnableHook(target);
    if (s != MH_OK) Log("couldn't hook %s (%s)", name, MH_StatusToString(s));
    return s == MH_OK;
}

// the game's shadow split comes from the area's lighting: the near map covers up
// to it, the far one from there. One setter writes it, and everything after
// reads what that wrote (the cascade fit, the mask pass, the materials doing
// their own shadow lookup), so scaling it there moves all of them together.
// A wider near map is coarser per metre, but the far map's blobby trees start
// twice as far out, where they're half the size on screen
constexpr DWORD kSetShadowRange = 0x7037f0;  // void __stdcall (int which, float metres), 0 is the split
constexpr DWORD kLighting = 0x4d07a00;       // pointer to the object it writes into
constexpr DWORD kSplitAt = 0x42c;
using SetRangeFn = void(__stdcall*)(int, float);
SetRangeFn oSetRange;
float g_gameSplit = 0;

float SplitScale() { return g_set.enabled ? g_set.splitScale : 1.0f; }

BYTE* Lighting() { return *(BYTE**)((BYTE*)GetModuleHandleW(nullptr) + kLighting); }

void __stdcall HkSetRange(int which, float metres) {
    if (which == 0) {
        if (metres != g_gameSplit) Log("area's shadow split %.1fm, ours %.1fm", metres, metres * SplitScale());
        g_gameSplit = metres;
        metres *= SplitScale();
    }
    oSetRange(which, metres);
}

// how the game fits each cascade around the camera, set from the area's lighting.
// 0, what every area we've seen uses, is a trapezoid warp refitted every frame:
// densest right by the camera and coarser further out, so the same patch of
// ground gains and loses detail as you walk, with a boundary between the two
// that follows you. 2 is a stable fit it ships and never uses: orthographic,
// sized from a sphere round the slice so turning doesn't resize it, and snapped
// to whole texels so moving doesn't swim
constexpr DWORD kSetFit = 0x7038b0;  // void __stdcall (int type)
constexpr DWORD kFitAt = 0x390;
constexpr int kStableFit = 2;
using SetFitFn = void(__stdcall*)(int);
SetFitFn oSetFit;
int g_gameFit = -1;

int FitType() { return g_set.enabled && g_set.stableMaps ? kStableFit : g_gameFit; }

void __stdcall HkSetFit(int type) {
    if (type != g_gameFit) Log("area's shadow fit %d, ours %d", type, g_set.enabled && g_set.stableMaps ? kStableFit : type);
    g_gameFit = type;
    oSetFit(FitType());
}

void HookSplit() {
    auto* at = (BYTE*)GetModuleHandleW(nullptr) + kSetShadowRange;
    // push ebp / mov ebp,esp / mov eax,[ebp+8] / mov ecx,[lighting] / movss xmm0,[ebp+0xc]
    // with the lighting address left out, since the exe can load somewhere else
    static const BYTE head[] = {0x55, 0x8B, 0xEC, 0x8B, 0x45, 0x08, 0x8B, 0x0D};
    static const BYTE tail[] = {0xF3, 0x0F, 0x10, 0x45, 0x0C};
    if (memcmp(at, head, sizeof head) || memcmp(at + 12, tail, sizeof tail)) {
        Log("not the exe this was made for, shadow split left alone");
        return;
    }
    Hook(at, (void*)HkSetRange, &oSetRange, "the shadow split");

    // push ebp / mov ebp,esp / mov eax,[ebp+8] / mov ecx,[lighting] / mov [ecx+0x390],eax
    auto* fit = (BYTE*)GetModuleHandleW(nullptr) + kSetFit;
    static const BYTE fitTail[] = {0x89, 0x81, 0x90, 0x03, 0x00, 0x00};
    if (memcmp(fit, head, sizeof head) || memcmp(fit + 12, fitTail, sizeof fitTail)) {
        Log("not the exe this was made for, shadow fit left alone");
        return;
    }
    Hook(fit, (void*)HkSetFit, &oSetFit, "the shadow fit");
}

// the setters won't run again until the next area loads, so a change goes
// straight into what they wrote
void ApplyLive() {
    BYTE* obj = Lighting();
    if (!obj) return;
    if (oSetRange && g_gameSplit > 0) *(float*)(obj + kSplitAt) = g_gameSplit * SplitScale();
    if (oSetFit && g_gameFit >= 0) *(int*)(obj + kFitAt) = FitType();
}

void ReloadIfChanged() {
    WIN32_FILE_ATTRIBUTE_DATA data{};
    if (!GetFileAttributesExW((g_dir + L"\\lr-shadows.ini").c_str(), GetFileExInfoStandard, &data)) return;
    if (CompareFileTime(&data.ftLastWriteTime, &g_iniStamp) == 0) return;
    g_iniStamp = data.ftLastWriteTime;
    LoadSettings();
    ApplyLive();
}

// F9 flips the split and fit back to the game's and forward again, for a
// before and after. The map size can't flip without remaking the device
bool g_keyDown = false;
DWORD g_nextReload = 0;

void Poll() {
    // Clear runs a few times a frame, plenty for a held key. How many is the
    // game's call, so the ini check goes by the clock instead
    DWORD now = GetTickCount();
    if ((LONG)(now - g_nextReload) >= 0) {
        g_nextReload = now + 1000;
        ReloadIfChanged();
    }
    bool key = g_set.toggleKey && (GetAsyncKeyState(g_set.toggleKey) & 0x8000) != 0;
    if (key && !g_keyDown) {
        g_set.enabled = !g_set.enabled;
        ApplyLive();
        Log("toggle: %s", g_set.enabled ? "ours" : "the game's");
    }
    g_keyDown = key;
}

// the shadow maps we made bigger carry a mark on their level 0 surface. A list kept
// here went stale: a D3D9Ex ResetEx keeps default pool textures, so the game never
// remade them, and clearing the list on reset left the atlas copy unscaled
// {3C1D2E6F-7A48-4B90-9C25-5E8F1A7D4B63}
DEFINE_GUID(kScaledMark, 0x3c1d2e6f, 0x7a48, 0x4b90, 0x9c, 0x25, 0x5e, 0x8f, 0x1a, 0x7d, 0x4b, 0x63);
int g_scale = 1;

using CreateTexFn = HRESULT(WINAPI*)(IDirect3DDevice9*, UINT, UINT, UINT, DWORD, D3DFORMAT, D3DPOOL,
                                     IDirect3DTexture9**, HANDLE*);
CreateTexFn oCreateTex;
HRESULT WINAPI HkCreateTex(IDirect3DDevice9* d, UINT w, UINT h, UINT lv, DWORD use, D3DFORMAT f, D3DPOOL p,
                           IDirect3DTexture9** out, HANDLE* sh) {
    bool cascade = (use & D3DUSAGE_RENDERTARGET) && f == D3DFMT_R32F && w == 1024 && (h == 1024 || h == 2048);
    bool cascadeDepth = (use & D3DUSAGE_DEPTHSTENCIL) && f == D3DFMT_D24S8 && w == 1024 && h == 1024;
    if (!(cascade || cascadeDepth) || g_scale == 1 || !out) return oCreateTex(d, w, h, lv, use, f, p, out, sh);
    HRESULT hr = oCreateTex(d, w * g_scale, h * g_scale, lv, use, f, p, out, sh);
    if (FAILED(hr)) {
        // not enough memory for the big one: the game's size still works
        Log("couldn't make a %ux%u shadow map, keeping %ux%u", w * g_scale, h * g_scale, w, h);
        return oCreateTex(d, w, h, lv, use, f, p, out, sh);
    }
    IDirect3DSurface9* s = nullptr;
    if (SUCCEEDED((*out)->GetSurfaceLevel(0, &s)) && s) {
        DWORD mark = 1;
        s->SetPrivateData(kScaledMark, &mark, sizeof(mark), 0);
        s->Release();
    }
    Log("shadow map %ux%u -> %ux%u", w, h, w * g_scale, h * g_scale);
    return hr;
}

bool IsScaled(IDirect3DSurface9* s) {
    DWORD mark = 0, size = sizeof(mark);
    return s && SUCCEEDED(s->GetPrivateData(kScaledMark, &mark, &size)) && mark == 1;
}

// the cascades go into the atlas with explicit 1024 rects
using StretchFn = HRESULT(WINAPI*)(IDirect3DDevice9*, IDirect3DSurface9*, const RECT*, IDirect3DSurface9*, const RECT*,
                                   D3DTEXTUREFILTERTYPE);
StretchFn oStretch;
HRESULT WINAPI HkStretch(IDirect3DDevice9* d, IDirect3DSurface9* s, const RECT* sr, IDirect3DSurface9* t,
                         const RECT* tr, D3DTEXTUREFILTERTYPE f) {
    RECT a, b;
    if (sr && IsScaled(s)) {
        a = {sr->left * g_scale, sr->top * g_scale, sr->right * g_scale, sr->bottom * g_scale};
        sr = &a;
    }
    if (tr && IsScaled(t)) {
        b = {tr->left * g_scale, tr->top * g_scale, tr->right * g_scale, tr->bottom * g_scale};
        tr = &b;
    }
    return oStretch(d, s, sr, t, tr, f);
}

// the game sets the viewport on its shadow maps to their old 1024 size itself, so a
// bigger map would only get its top left corner drawn. Checked against what's really
// bound, right before every draw and clear: a flag kept from SetRenderTarget went stale
// across a Reset (which puts the back buffer back without one) and scaled the game's
// small bloom passes on the logo screens
int g_vpLogged = 0;

// the bound shadow map's real size, or false if rt0 isn't one of ours
bool OnScaled(IDirect3DDevice9* d, UINT* w, UINT* h) {
    if (g_scale == 1) return false;
    IDirect3DSurface9* rt = nullptr;
    if (FAILED(d->GetRenderTarget(0, &rt)) || !rt) return false;
    D3DSURFACE_DESC sd{};
    bool ours = IsScaled(rt) && SUCCEEDED(rt->GetDesc(&sd));
    rt->Release();
    *w = sd.Width;
    *h = sd.Height;
    return ours;
}

void FixViewport(IDirect3DDevice9* d) {
    UINT w = 0, h = 0;
    if (!OnScaled(d, &w, &h)) return;
    D3DVIEWPORT9 vp{};
    // only the game's own old full size gets scaled, never anything else it might set
    if (SUCCEEDED(d->GetViewport(&vp)) && vp.X == 0 && vp.Y == 0 && vp.Width * g_scale == w &&
        vp.Height * g_scale == h) {
        if (g_vpLogged++ < 4)
            Log("viewport on a %ux%u shadow map was %lux%lu, scaling it", w, h, vp.Width, vp.Height);
        vp.Width = w;
        vp.Height = h;
        d->SetViewport(&vp);
    }
    DWORD scissor = FALSE;
    RECT r{};
    if (SUCCEEDED(d->GetRenderState(D3DRS_SCISSORTESTENABLE, &scissor)) && scissor &&
        SUCCEEDED(d->GetScissorRect(&r)) && r.left == 0 && r.top == 0 && (UINT)r.right * g_scale == w &&
        (UINT)r.bottom * g_scale == h) {
        if (g_vpLogged++ < 8) Log("scissor on a shadow map was %ldx%ld, scaling it", r.right, r.bottom);
        r.right = w;
        r.bottom = h;
        d->SetScissorRect(&r);
    }
}

using DrawFn = HRESULT(WINAPI*)(IDirect3DDevice9*, D3DPRIMITIVETYPE, UINT, UINT);
DrawFn oDraw;
HRESULT WINAPI HkDraw(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, UINT start, UINT count) {
    FixViewport(d);
    return oDraw(d, t, start, count);
}

using DrawIdxFn = HRESULT(WINAPI*)(IDirect3DDevice9*, D3DPRIMITIVETYPE, INT, UINT, UINT, UINT, UINT);
DrawIdxFn oDrawIdx;
HRESULT WINAPI HkDrawIdx(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, INT base, UINT mn, UINT nv, UINT si, UINT pc) {
    FixViewport(d);
    return oDrawIdx(d, t, base, mn, nv, si, pc);
}

using DrawUpFn = HRESULT(WINAPI*)(IDirect3DDevice9*, D3DPRIMITIVETYPE, UINT, const void*, UINT);
DrawUpFn oDrawUp;
HRESULT WINAPI HkDrawUp(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, UINT count, const void* v, UINT stride) {
    FixViewport(d);
    return oDrawUp(d, t, count, v, stride);
}

using ClearFn = HRESULT(WINAPI*)(IDirect3DDevice9*, DWORD, const D3DRECT*, DWORD, D3DCOLOR, float, DWORD);
ClearFn oClear;
HRESULT WINAPI HkClear(IDirect3DDevice9* d, DWORD n, const D3DRECT* r, DWORD f, D3DCOLOR c, float z, DWORD s) {
    Poll();
    FixViewport(d);
    UINT w = 0, h = 0;
    if (n && r && n <= 16 && OnScaled(d, &w, &h)) {
        D3DRECT big[16];
        for (DWORD i = 0; i < n; i++)
            big[i] = {r[i].x1 * g_scale, r[i].y1 * g_scale, r[i].x2 * g_scale, r[i].y2 * g_scale};
        return oClear(d, n, big, f, c, z, s);
    }
    return oClear(d, n, r, f, c, z, s);
}

// Savior's Patch (a dinput8.dll beside the exe with SaviorsPatch.ini next to it)
// has its own ShadowMapRes. Two mods resizing the same maps is how one of them
// ends up drawing into a corner, so unless it's left at the game's 1024 the map
// size is its call. Its ini has no sections, so it's read as plain lines, and a
// missing key counts as it resizing
bool SaviorsHasMaps() {
    wchar_t exe[MAX_PATH]{};
    GetModuleFileNameW(nullptr, exe, MAX_PATH);
    std::wstring dir = exe;
    dir.resize(dir.find_last_of(L"\\/"));
    if (GetFileAttributesW((dir + L"\\dinput8.dll").c_str()) == INVALID_FILE_ATTRIBUTES) return false;
    FILE* f = nullptr;
    if (_wfopen_s(&f, (dir + L"\\SaviorsPatch.ini").c_str(), L"r") != 0 || !f) return false;
    bool resizes = true;
    char line[256];
    while (fgets(line, sizeof line, f))
        if (strncmp(line, "ShadowMapRes=", 13) == 0) {
            resizes = atoi(line + 13) != 1024;
            break;
        }
    fclose(f);
    return resizes;
}

void SetupDevice(IDirect3DDevice9* dev) {
    if (g_deviceDone) return;
    g_deviceDone = true;
    // off means the game's maps too, not just its split and fit
    g_scale = g_set.enabled ? g_set.mapSize / 1024 : 1;
    if (g_scale > 1 && SaviorsHasMaps()) {
        g_scale = 1;
        Log("Savior's Patch sets its own shadow map size, so ours stays out of it");
    }
    void** vt = *(void***)dev;
    // Clear carries F9 and the ini reload, so it stays even if the scaling can't
    Hook(vt[43], (void*)HkClear, &oClear, "Clear");
    bool ok = oClear && Hook(vt[23], (void*)HkCreateTex, &oCreateTex, "CreateTexture") &&
              Hook(vt[34], (void*)HkStretch, &oStretch, "StretchRect") &&
              Hook(vt[81], (void*)HkDraw, &oDraw, "DrawPrimitive") &&
              Hook(vt[82], (void*)HkDrawIdx, &oDrawIdx, "DrawIndexedPrimitive") &&
              Hook(vt[83], (void*)HkDrawUp, &oDrawUp, "DrawPrimitiveUP");
    if (!ok) {
        // a scaled map without the scaled copy rects would cut the far cascade off.
        // Only the scaling goes: the split and fit work on the game's own maps
        for (void* at : {vt[23], vt[34], vt[81], vt[82], vt[83]}) MH_DisableHook(at);
        g_scale = 1;
        Log("couldn't hook the device, maps are the game's size");
        return;
    }
    Log("ready, maps at %d", g_scale * 1024);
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
    if (d3d && !oCreateDevice) Hook((*(void***)d3d)[16], (void*)HkCreateDevice, &oCreateDevice, "CreateDevice");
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
    }
    return hr;
}

}  // namespace

BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID) {
    if (reason != DLL_PROCESS_ATTACH) return TRUE;
    DisableThreadLibraryCalls(module);
    wchar_t path[MAX_PATH]{};
    GetModuleFileNameW(module, path, MAX_PATH);
    g_dir = path;
    g_dir.resize(g_dir.find_last_of(L"\\/"));
    DeleteFileW((g_dir + L"\\lr-shadows.log").c_str());
    ReloadIfChanged();
    if (!g_iniStamp.dwLowDateTime) LoadSettings();
    // hooked here rather than on a thread: the game makes its device right after add-ons load
    MH_Initialize();
    HMODULE d3d9 = GetModuleHandleW(L"d3d9.dll");
    bool plain = d3d9 && Hook((void*)GetProcAddress(d3d9, "Direct3DCreate9"), (void*)HkCreate9, &oCreate9,
                              "Direct3DCreate9");
    bool ex = d3d9 && Hook((void*)GetProcAddress(d3d9, "Direct3DCreate9Ex"), (void*)HkCreate9Ex, &oCreate9Ex,
                           "Direct3DCreate9Ex");
    if (!plain && !ex) Log("couldn't reach d3d9, maps are the game's size");
    HookSplit();
    return TRUE;
}
