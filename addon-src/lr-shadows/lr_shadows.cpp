// Sharper sun shadows for Lightning Returns, as a NovaFix add-on.
//
// The game draws two 1024x1024 R32F cascades, near and far, and StretchRects
// them into one 1024x2048 atlas that its own shadow filter reads. The filter,
// the split and the warped fit are all fine; the maps are just small for a
// 1440p or 4K screen. So they're made bigger (MapSize) and everything that
// assumes 1024 gets scaled to match: the atlas copy's rects, the viewport and
// scissor the game sets on them, and its Clear rects.
//
// Tried and dropped: a soft PCSS filter (fuzzy, crawled on moving edges), a
// wider split (blurrier up close in towns) and the game's unused stable fit
// (leaf shadows flickered). The game's own look on bigger maps beat all three.

#include <windows.h>
#include <initguid.h>
#include <d3d9.h>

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

bool g_deviceDone = false;
int g_scale = 1;

// read once: the maps are made with the device, so nothing here can change live
int MapScale() {
    std::wstring ini = g_dir + L"\\lr-shadows.ini";
    bool enabled = GetPrivateProfileIntW(L"Shadows", L"Enabled", 1, ini.c_str()) != 0;
    int size = GetPrivateProfileIntW(L"Shadows", L"MapSize", 2048, ini.c_str());
    if (size != 1024 && size != 2048 && size != 4096) size = 2048;
    Log("settings: on %d, maps %d", enabled, size);
    return enabled ? size / 1024 : 1;
}

template <typename T>
bool Hook(void* target, void* detour, T* original, const char* name) {
    if (!target) return false;
    MH_STATUS s = MH_CreateHook(target, detour, reinterpret_cast<void**>(original));
    if (s == MH_OK) s = MH_EnableHook(target);
    if (s != MH_OK) Log("couldn't hook %s (%s)", name, MH_StatusToString(s));
    return s == MH_OK;
}

// the shadow maps we made bigger carry a mark on their level 0 surface. A list kept
// here went stale: a D3D9Ex ResetEx keeps default pool textures, so the game never
// remade them, and clearing the list on reset left the atlas copy unscaled
// {3C1D2E6F-7A48-4B90-9C25-5E8F1A7D4B63}
DEFINE_GUID(kScaledMark, 0x3c1d2e6f, 0x7a48, 0x4b90, 0x9c, 0x25, 0x5e, 0x8f, 0x1a, 0x7d, 0x4b, 0x63);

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
    int scale = MapScale();
    if (scale == 1) return;
    if (SaviorsHasMaps()) {
        Log("Savior's Patch sets its own shadow map size, so ours stays out of it");
        return;
    }
    void** vt = *(void***)dev;
    bool ok = Hook(vt[23], (void*)HkCreateTex, &oCreateTex, "CreateTexture") &&
              Hook(vt[34], (void*)HkStretch, &oStretch, "StretchRect") &&
              Hook(vt[81], (void*)HkDraw, &oDraw, "DrawPrimitive") &&
              Hook(vt[82], (void*)HkDrawIdx, &oDrawIdx, "DrawIndexedPrimitive") &&
              Hook(vt[83], (void*)HkDrawUp, &oDrawUp, "DrawPrimitiveUP") &&
              Hook(vt[43], (void*)HkClear, &oClear, "Clear");
    if (!ok) {
        // a scaled map without the scaled copy rects would cut the far cascade off,
        // and g_scale is still 1 here, so nothing's been made big yet
        MH_DisableHook(MH_ALL_HOOKS);
        Log("couldn't hook the device, shadows are the game's");
        return;
    }
    g_scale = scale;
    Log("ready, maps at %d", scale * 1024);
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
    // hooked here rather than on a thread: the game makes its device right after add-ons load
    MH_Initialize();
    HMODULE d3d9 = GetModuleHandleW(L"d3d9.dll");
    bool plain = d3d9 && Hook((void*)GetProcAddress(d3d9, "Direct3DCreate9"), (void*)HkCreate9, &oCreate9,
                              "Direct3DCreate9");
    bool ex = d3d9 && Hook((void*)GetProcAddress(d3d9, "Direct3DCreate9Ex"), (void*)HkCreate9Ex, &oCreate9Ex,
                           "Direct3DCreate9Ex");
    if (!plain && !ex) Log("couldn't reach d3d9, shadows are the game's");
    return TRUE;
}
