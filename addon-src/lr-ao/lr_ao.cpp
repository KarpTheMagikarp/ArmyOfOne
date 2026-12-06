// Ambient occlusion for Lightning Returns, as a NovaFix add-on.
//
// LR draws a depth prepass into an MSAA R32F of linear view depth and resolves it
// with StretchRect into a plain texture its lighting reads. A few calls later it
// resolves the lit opaque colour the same way, before any transparents, post or
// HUD. That second resolve is where the AO goes: the shade is multiplied into the
// MSAA colour target right before it's resolved, so fog, glow and our ReShade
// grade all land on top of it the way they would on the game's own shading.
//
// ReShade can't do this from the outside because its depth add-on can't read an
// MSAA depth buffer, and Savior's Patch has its own AO but it's opt-in to a mod
// we don't want to depend on. If Savior's AO is on, this stands down.

#include <windows.h>
#include <initguid.h>
#include <d3d9.h>
#include <d3dcompiler.h>
#include <MinHook.h>

#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <string>
#include <vector>

namespace {

const char kShader[] =
#include "lr_ao_hlsl.inc"
    ;

std::wstring g_dir;

// the shader compile has a thread of its own, and a second open of the log while
// the first has it fails, which would drop the line
SRWLOCK g_logLock = SRWLOCK_INIT;

void Log(const char* format, ...) {
    AcquireSRWLockExclusive(&g_logLock);
    FILE* file = nullptr;
    if (_wfopen_s(&file, (g_dir + L"\\lr-ao.log").c_str(), L"a") == 0 && file) {
        va_list args;
        va_start(args, format);
        vfprintf(file, format, args);
        va_end(args);
        fputc('\n', file);
        fclose(file);
    }
    ReleaseSRWLockExclusive(&g_logLock);
}

struct Settings {
    bool enabled = true;
    float strength = 3.0f;
    float radius = 0.75f;
    float angle = 0.62f;
    float litStart = 0.12f;
    float litEnd = 0.45f;
    float litProtect = 0.85f;
    float nearStart = 3.0f;
    float nearEnd = 16.0f;
    float fov = 0.45f;
    float fadeStart = 30.0f;
    float fadeEnd = 90.0f;
    float sky = 1500.0f;
    bool debug = false;
    int toggleKey = VK_F10;
};

Settings g_set;
bool g_saviorsAo = false;
bool g_toggledOff = false;
FILETIME g_iniTime{};

float IniFloat(const std::wstring& ini, const wchar_t* key, float fallback) {
    wchar_t buf[64]{};
    GetPrivateProfileStringW(L"AO", key, L"", buf, 64, ini.c_str());
    if (!buf[0]) return fallback;
    wchar_t* end = nullptr;
    float v = wcstof(buf, &end);
    return end != buf && std::isfinite(v) ? v : fallback;
}

// picked up live, so tuning in game is a matter of saving the file
void LoadSettings(bool force) {
    std::wstring ini = g_dir + L"\\lr-ao.ini";
    WIN32_FILE_ATTRIBUTE_DATA attr{};
    // no ini means the defaults above, which are the shipped ini's values
    if (!GetFileAttributesExW(ini.c_str(), GetFileExInfoStandard, &attr)) return;
    if (!force && CompareFileTime(&attr.ftLastWriteTime, &g_iniTime) == 0) return;
    g_iniTime = attr.ftLastWriteTime;
    Settings s;
    s.enabled = GetPrivateProfileIntW(L"AO", L"Enabled", 1, ini.c_str()) != 0;
    s.strength = IniFloat(ini, L"Strength", s.strength);
    s.radius = IniFloat(ini, L"Radius", s.radius);
    s.angle = IniFloat(ini, L"AngleBias", s.angle);
    s.litProtect = IniFloat(ini, L"LitProtect", s.litProtect);
    s.litStart = IniFloat(ini, L"LitStart", s.litStart);
    s.litEnd = IniFloat(ini, L"LitEnd", s.litEnd);
    s.nearStart = IniFloat(ini, L"NearStart", s.nearStart);
    s.nearEnd = IniFloat(ini, L"NearEnd", s.nearEnd);
    s.fov = IniFloat(ini, L"Fov", s.fov);
    s.fadeStart = IniFloat(ini, L"FadeStart", s.fadeStart);
    s.fadeEnd = IniFloat(ini, L"FadeEnd", s.fadeEnd);
    s.sky = IniFloat(ini, L"Sky", s.sky);
    s.debug = GetPrivateProfileIntW(L"AO", L"Debug", 0, ini.c_str()) != 0;
    s.toggleKey = GetPrivateProfileIntW(L"AO", L"ToggleKey", VK_F10, ini.c_str());
    // the shader divides by these, so keep them out of the ditch
    if (s.radius < 0.05f) s.radius = 0.05f;
    if (s.fov < 0.05f) s.fov = 0.05f;
    if (s.strength < 0.0f) s.strength = 0.0f;
    s.angle = s.angle < 0.0f ? 0.0f : s.angle > 0.9f ? 0.9f : s.angle;
    if (s.fadeEnd <= s.fadeStart) s.fadeEnd = s.fadeStart + 1.0f;
    if (s.litEnd <= s.litStart) s.litEnd = s.litStart + 0.01f;
    s.litProtect = s.litProtect < 0.0f ? 0.0f : s.litProtect > 1.0f ? 1.0f : s.litProtect;
    g_set = s;
    Log("settings: enabled %d strength %.2f radius %.2f angle %.2f lit %.2f %.2f-%.2f near %.1f-%.1f fov %.2f fade %.0f-%.0f sky %.0f debug %d key %d",
        s.enabled, s.strength, s.radius, s.angle, s.litProtect, s.litStart, s.litEnd, s.nearStart, s.nearEnd, s.fov, s.fadeStart, s.fadeEnd, s.sky, s.debug, s.toggleKey);
}

// a dinput8.dll is only Savior's if it names its own ini: LayeredFS and ASI
// loaders are dinput8.dll too, and LR imports the system one regardless. One that's there but can't be read counts as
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

// Savior's ini has no sections worth trusting across versions, so just look for
// the key anywhere. Only counts if the dinput8 that got loaded is the one beside
// the exe: LR imports the system one itself, and removing Savior's leaves its ini
bool SaviorsAoOn() {
    wchar_t exe[MAX_PATH]{};
    GetModuleFileNameW(nullptr, exe, MAX_PATH);
    std::wstring root = exe;
    root.resize(root.find_last_of(L"\\/"));
    HMODULE di = GetModuleHandleW(L"dinput8.dll");
    wchar_t from[MAX_PATH]{};
    if (!di || !GetModuleFileNameW(di, from, MAX_PATH) || _wcsicmp(from, (root + L"\\dinput8.dll").c_str()) != 0 ||
        !IsSaviors(from))
        return false;
    FILE* file = nullptr;
    if (_wfopen_s(&file, (root + L"\\SaviorsPatch.ini").c_str(), L"r") != 0 || !file) return false;
    char line[256];
    bool on = false;
    while (fgets(line, sizeof(line), file)) {
        char* p = line;
        while (*p == ' ' || *p == '\t') p++;
        if (_strnicmp(p, "AoEnable", 8) != 0) continue;
        p += 8;
        while (*p == ' ' || *p == '\t' || *p == '=') p++;
        on = atoi(p) != 0;
    }
    fclose(file);
    return on;
}

using CompileFn = HRESULT(WINAPI*)(LPCVOID, SIZE_T, LPCSTR, const D3D_SHADER_MACRO*, ID3DInclude*, LPCSTR,
                                   LPCSTR, UINT, UINT, ID3DBlob**, ID3DBlob**);

IDirect3DVertexShader9* g_quad = nullptr;
IDirect3DPixelShader9* g_occlusion = nullptr;
IDirect3DPixelShader9* g_blur = nullptr;
IDirect3DPixelShader9* g_apply = nullptr;
bool g_broken = false;

ID3DBlob* Compile(CompileFn compile, const char* entry, const char* target) {
    ID3DBlob* code = nullptr;
    ID3DBlob* errors = nullptr;
    HRESULT hr = compile(kShader, sizeof(kShader) - 1, "lr_ao.hlsl", nullptr, nullptr, entry, target,
                         D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &code, &errors);
    if (errors) {
        Log("%s %s: %.*s", entry, FAILED(hr) ? "failed" : "warnings", (int)errors->GetBufferSize(),
            (const char*)errors->GetBufferPointer());
        errors->Release();
    }
    return SUCCEEDED(hr) ? code : nullptr;
}

// d3dcompiler_47 ships with Windows 10 and up, so the source rides along and gets
// compiled at launch instead of shipping bytecode we can't build here. It needs no
// device, so it runs on a thread from DllMain while the game works its way to
// making one, about a second later
struct Entry {
    const char* name;
    const char* target;
    ID3DBlob* code;
};
Entry g_entries[] = {{"Quad", "vs_3_0", nullptr}, {"Occlusion", "ps_3_0", nullptr},
                     {"Blur", "ps_3_0", nullptr}, {"Apply", "ps_3_0", nullptr}};
// whoever gets here first compiles, the thread or the device setup. The thread
// only claims it once d3dcompiler is loaded and found, and signals the moment it's done
// rather than being waited out, since a thread's exit takes the loader lock too.
// So a device made under that lock never waits on something that needs it
LONG g_claimed = 0;
HANDLE g_compiled = nullptr;

CompileFn FindCompiler() {
    HMODULE lib = LoadLibraryW(L"d3dcompiler_47.dll");
    return lib ? (CompileFn)(void*)GetProcAddress(lib, "D3DCompile") : nullptr;
}

void CompileWith(CompileFn compile) {
    if (!compile) {
        Log("no d3dcompiler_47.dll, AO is off");
        return;
    }
    for (auto& e : g_entries) e.code = Compile(compile, e.name, e.target);
}

DWORD WINAPI CompileEarly(void*) {
    CompileFn compile = FindCompiler();
    if (InterlockedExchange(&g_claimed, 1) == 0) {
        CompileWith(compile);
        SetEvent(g_compiled);
    }
    return 0;
}

bool BuildShaders(IDirect3DDevice9* dev) {
    DWORD start = GetTickCount();
    if (InterlockedExchange(&g_claimed, 1) == 0) CompileWith(FindCompiler());
    else WaitForSingleObject(g_compiled, INFINITE);
    auto code = [](int i) { return g_entries[i].code ? (const DWORD*)g_entries[i].code->GetBufferPointer() : nullptr; };
    bool ok = code(0) && code(1) && code(2) && code(3) && SUCCEEDED(dev->CreateVertexShader(code(0), &g_quad)) &&
              SUCCEEDED(dev->CreatePixelShader(code(1), &g_occlusion)) &&
              SUCCEEDED(dev->CreatePixelShader(code(2), &g_blur)) &&
              SUCCEEDED(dev->CreatePixelShader(code(3), &g_apply));
    for (auto& e : g_entries) {
        if (e.code) e.code->Release();
        e.code = nullptr;
    }
    Log("shaders: %s, %lums held up the device", ok ? "ready" : "failed, AO is off", GetTickCount() - start);
    return ok;
}

// half size ping-pong: x is the AO, y the depth it was taken at so the blur and
// the upsample can tell a wall from whoever's in front of it
IDirect3DTexture9* g_half[2]{};
UINT g_halfW = 0, g_halfH = 0;
// a plain copy of the lit frame, so the apply pass can see how bright each pixel is.
// Blending into the MSAA target keeps every sample's own colour; only the amount
// comes from the copy
IDirect3DTexture9* g_scene = nullptr;
D3DFORMAT g_sceneFormat = D3DFMT_UNKNOWN;
IDirect3DStateBlock9* g_saved = nullptr;

void ReleaseTargets() {
    for (auto& t : g_half) {
        if (t) t->Release();
        t = nullptr;
    }
    if (g_saved) g_saved->Release();
    g_saved = nullptr;
    if (g_scene) g_scene->Release();
    g_scene = nullptr;
    g_halfW = g_halfH = 0;
}

bool EnsureTargets(IDirect3DDevice9* dev, UINT w, UINT h, D3DFORMAT format) {
    UINT hw = (w + 1) / 2, hh = (h + 1) / 2;
    if (g_half[0] && hw == g_halfW && hh == g_halfH && format == g_sceneFormat) return true;
    ReleaseTargets();
    for (auto& t : g_half) {
        if (FAILED(dev->CreateTexture(hw, hh, 1, D3DUSAGE_RENDERTARGET, D3DFMT_G16R16F, D3DPOOL_DEFAULT, &t, nullptr)) &&
            FAILED(dev->CreateTexture(hw, hh, 1, D3DUSAGE_RENDERTARGET, D3DFMT_A16B16G16R16F, D3DPOOL_DEFAULT, &t, nullptr))) {
            Log("couldn't make the %ux%u AO targets", hw, hh);
            ReleaseTargets();
            return false;
        }
    }
    // without it the AO still works, just without sparing lit surfaces
    if (FAILED(dev->CreateTexture(w, h, 1, D3DUSAGE_RENDERTARGET, format, D3DPOOL_DEFAULT, &g_scene, nullptr))) {
        Log("no scene copy in format %d, lit surfaces won't be spared", format);
        g_scene = nullptr;
    }
    g_sceneFormat = format;
    if (FAILED(dev->CreateStateBlock(D3DSBT_ALL, &g_saved))) {
        ReleaseTargets();
        return false;
    }
    g_halfW = hw;
    g_halfH = hh;
    Log("AO targets %ux%u for a %ux%u frame", hw, hh, w, h);
    return true;
}

using StretchFn = HRESULT(WINAPI*)(IDirect3DDevice9*, IDirect3DSurface9*, const RECT*, IDirect3DSurface9*, const RECT*, D3DTEXTUREFILTERTYPE);
StretchFn oStretch;

struct Vertex { float x, y, z, u, v; };
const Vertex kQuad[4] = {{-1, 1, 0, 0, 0}, {1, 1, 0, 1, 0}, {-1, -1, 0, 0, 1}, {1, -1, 0, 1, 1}};

void Pass(IDirect3DDevice9* dev, IDirect3DSurface9* target, UINT w, UINT h, IDirect3DPixelShader9* ps,
          const float step[4]) {
    dev->SetRenderTarget(0, target);
    // D3D9 puts pixel centres half a texel off from texel centres; nudging the
    // quad lines them back up so a point sample reads the texel it's sitting on
    float pixel[4] = {1.0f / w, 1.0f / h, -1.0f / w, 1.0f / h};
    dev->SetVertexShaderConstantF(0, pixel, 1);
    dev->SetPixelShaderConstantF(0, pixel, 1);
    dev->SetPixelShaderConstantF(3, step, 1);
    dev->SetPixelShader(ps);
    dev->DrawPrimitiveUP(D3DPT_TRIANGLESTRIP, 2, kQuad, sizeof(Vertex));
}

void RunAo(IDirect3DDevice9* dev, IDirect3DSurface9* scene, IDirect3DTexture9* depth, UINT w, UINT h, D3DFORMAT format) {
    if (!EnsureTargets(dev, w, h, format)) return;
    bool lit = false;
    if (g_scene && g_set.litProtect > 0.0f) {
        IDirect3DSurface9* copy = nullptr;
        g_scene->GetSurfaceLevel(0, &copy);
        lit = SUCCEEDED(oStretch(dev, scene, nullptr, copy, nullptr, D3DTEXF_NONE));
        copy->Release();
    }
    g_saved->Capture();
    IDirect3DSurface9* rt[4]{};
    for (DWORD i = 0; i < 4; i++) dev->GetRenderTarget(i, &rt[i]);
    IDirect3DSurface9* ds = nullptr;
    dev->GetDepthStencilSurface(&ds);

    for (DWORD i = 1; i < 4; i++) dev->SetRenderTarget(i, nullptr);
    dev->SetDepthStencilSurface(nullptr);
    const DWORD states[][2] = {
        {D3DRS_ZENABLE, FALSE}, {D3DRS_ZWRITEENABLE, FALSE}, {D3DRS_STENCILENABLE, FALSE},
        {D3DRS_ALPHATESTENABLE, FALSE}, {D3DRS_ALPHABLENDENABLE, FALSE}, {D3DRS_SEPARATEALPHABLENDENABLE, FALSE},
        {D3DRS_BLENDOP, D3DBLENDOP_ADD}, {D3DRS_CULLMODE, D3DCULL_NONE}, {D3DRS_FILLMODE, D3DFILL_SOLID},
        {D3DRS_SCISSORTESTENABLE, FALSE}, {D3DRS_SRGBWRITEENABLE, FALSE}, {D3DRS_CLIPPLANEENABLE, 0},
        {D3DRS_COLORWRITEENABLE, 0xF}, {D3DRS_MULTISAMPLEMASK, 0xFFFFFFFF}, {D3DRS_FOGENABLE, FALSE}};
    for (auto& s : states) dev->SetRenderState((D3DRENDERSTATETYPE)s[0], s[1]);
    for (DWORD i = 0; i < 3; i++) {
        dev->SetSamplerState(i, D3DSAMP_ADDRESSU, D3DTADDRESS_CLAMP);
        dev->SetSamplerState(i, D3DSAMP_ADDRESSV, D3DTADDRESS_CLAMP);
        dev->SetSamplerState(i, D3DSAMP_MINFILTER, D3DTEXF_POINT);
        dev->SetSamplerState(i, D3DSAMP_MAGFILTER, D3DTEXF_POINT);
        dev->SetSamplerState(i, D3DSAMP_MIPFILTER, D3DTEXF_NONE);
        dev->SetSamplerState(i, D3DSAMP_SRGBTEXTURE, FALSE);
        dev->SetSamplerState(i, D3DSAMP_MAXMIPLEVEL, 0);
    }
    dev->SetVertexShader(g_quad);
    dev->SetFVF(D3DFVF_XYZ | D3DFVF_TEX1);

    float shape[4] = {g_set.radius, g_set.strength, g_set.fov, (float)w / (float)h};
    float fade[4] = {g_set.fadeStart, g_set.fadeEnd, g_set.sky, g_set.angle};
    dev->SetPixelShaderConstantF(1, shape, 1);
    dev->SetPixelShaderConstantF(2, fade, 1);
    float spare[4] = {g_set.litStart, g_set.litEnd, lit ? g_set.litProtect : 0.0f, 0.0f};
    dev->SetPixelShaderConstantF(4, spare, 1);
    float closeIn[4] = {g_set.nearStart, g_set.nearEnd, 0.0f, 0.0f};
    dev->SetPixelShaderConstantF(5, closeIn, 1);
    dev->SetTexture(0, depth);

    IDirect3DSurface9* half[2]{};
    g_half[0]->GetSurfaceLevel(0, &half[0]);
    g_half[1]->GetSurfaceLevel(0, &half[1]);
    float full[4] = {1.0f / w, 1.0f / h, 0.0f, 0.0f};
    dev->SetTexture(1, nullptr);
    Pass(dev, half[0], g_halfW, g_halfH, g_occlusion, full);
    float across[4] = {full[0], full[1], 1.0f / g_halfW, 0.0f};
    dev->SetTexture(1, g_half[0]);
    Pass(dev, half[1], g_halfW, g_halfH, g_blur, across);
    float down[4] = {full[0], full[1], 0.0f, 1.0f / g_halfH};
    dev->SetTexture(1, g_half[1]);
    Pass(dev, half[0], g_halfW, g_halfH, g_blur, down);

    // multiplied in, colour only: the game may be keeping something in alpha
    if (!g_set.debug) {
        dev->SetRenderState(D3DRS_ALPHABLENDENABLE, TRUE);
        dev->SetRenderState(D3DRS_SRCBLEND, D3DBLEND_ZERO);
        dev->SetRenderState(D3DRS_DESTBLEND, D3DBLEND_SRCCOLOR);
    }
    dev->SetRenderState(D3DRS_COLORWRITEENABLE, 0x7);
    dev->SetTexture(1, g_half[0]);
    dev->SetTexture(2, lit ? g_scene : nullptr);
    Pass(dev, scene, w, h, g_apply, full);

    half[0]->Release();
    half[1]->Release();
    for (DWORD i = 0; i < 4; i++) {
        dev->SetRenderTarget(i, rt[i]);
        if (rt[i]) rt[i]->Release();
    }
    dev->SetDepthStencilSurface(ds);
    if (ds) ds->Release();
    // after the targets, since setting target 0 resets the viewport
    g_saved->Apply();
}

bool IsDepth(const D3DSURFACE_DESC& d) {
    return d.Format == D3DFMT_R32F && d.Width >= 640;
}

// a frame here starts at the depth resolve rather than at present: LR copies last
// frame's colour target once before that, and that copy must stay clean
IDirect3DTexture9* g_depth = nullptr;   // not held: only used until the frame's colour resolve
UINT g_depthW = 0, g_depthH = 0;
bool g_pending = false;
// without MSAA there's no resolve: the prepass draws straight into a plain R32F
// texture, so the depth is ready the moment the game moves its target off it
bool g_depthFromTarget = false;
bool g_depthSeenThisFrame = false;
bool g_resolveSeen = false;     // once the MSAA path has shown up, it's the one to trust
UINT g_frameW = 0, g_frameH = 0;
IDirect3DSurface9* g_rt0 = nullptr;     // not held, only compared
bool g_rt0Depth = false;
long g_frames = 0, g_ran = 0, g_depthResolves = 0, g_presents = 0, g_passes = 0;
DWORD g_lastCount = 0;
int g_unknown = 0;

HRESULT WINAPI HkStretch(IDirect3DDevice9* dev, IDirect3DSurface9* src, const RECT* sr, IDirect3DSurface9* dst,
                         const RECT* dr, D3DTEXTUREFILTERTYPE f) {
    if (g_broken || !src || !dst) return oStretch(dev, src, sr, dst, dr, f);
    D3DSURFACE_DESC s{}, d{};
    src->GetDesc(&s);
    dst->GetDesc(&d);
    if (IsDepth(s) && IsDepth(d) && s.MultiSampleType != D3DMULTISAMPLE_NONE && d.MultiSampleType == D3DMULTISAMPLE_NONE &&
        s.Width == d.Width && s.Height == d.Height && !sr && !dr) {
        HRESULT hr = oStretch(dev, src, sr, dst, dr, f);
        IDirect3DTexture9* tex = nullptr;
        if (SUCCEEDED(hr) && SUCCEEDED(dst->GetContainer(IID_IDirect3DTexture9, (void**)&tex)) && tex) {
            g_depth = tex;
            g_depthResolves++;
            g_depthFromTarget = false;
            g_resolveSeen = true;
            tex->Release();
            g_depthW = d.Width;
            g_depthH = d.Height;
            g_pending = true;
        }
        return hr;
    }
    bool scene = g_depthFromTarget ? s.MultiSampleType == D3DMULTISAMPLE_NONE : s.MultiSampleType != D3DMULTISAMPLE_NONE;
    if (g_pending && scene && s.Format != D3DFMT_R32F && s.Width == g_depthW && s.Height == g_depthH && !sr) {
        g_pending = false;
        if (g_set.enabled && !g_toggledOff && !g_saviorsAo) {
            RunAo(dev, src, g_depth, s.Width, s.Height, s.Format);
            g_passes++;
            static bool said = false;
            if (!said) { said = true; Log("depth found by %s", g_depthFromTarget ? "the prepass target" : "the msaa resolve"); }
            if (g_ran++ == 0) Log("first AO pass at %ux%u, msaa %d", s.Width, s.Height, s.MultiSampleType);
        }
        return oStretch(dev, src, sr, dst, dr, f);
    }
    // until the depth turns up, what does go by is logged, so a setup this doesn't
    // know yet says where to look
    if (g_ran == 0 && g_unknown < 24 && s.Width >= 640) {
        g_unknown++;
        Log("stretch %ux%u fmt %d msaa %d -> %ux%u fmt %d msaa %d", s.Width, s.Height, s.Format, s.MultiSampleType,
            d.Width, d.Height, d.Format, d.MultiSampleType);
    }
    return oStretch(dev, src, sr, dst, dr, f);
}

using SetRtFn = HRESULT(WINAPI*)(IDirect3DDevice9*, DWORD, IDirect3DSurface9*);
SetRtFn oSetRt;

bool IsFrameDepth(IDirect3DSurface9* s) {
    if (!s || !g_frameW) return false;
    D3DSURFACE_DESC d{};
    s->GetDesc(&d);
    return d.Format == D3DFMT_R32F && d.MultiSampleType == D3DMULTISAMPLE_NONE && d.Width == g_frameW &&
           d.Height == g_frameH && (d.Usage & D3DUSAGE_RENDERTARGET);
}

HRESULT WINAPI HkSetRt(IDirect3DDevice9* dev, DWORD index, IDirect3DSurface9* s) {
    if (index == 0 && s != g_rt0 && !g_broken) {
        // only the first time a frame finishes with it: later passes reuse the
        // same target for transparents, and by then the opaque colour is resolved
        if (g_rt0Depth && !g_depthSeenThisFrame && !g_resolveSeen) {
            IDirect3DTexture9* tex = nullptr;
            if (SUCCEEDED(g_rt0->GetContainer(IID_IDirect3DTexture9, (void**)&tex)) && tex) {
                g_depth = tex;
                tex->Release();
                g_depthW = g_frameW;
                g_depthH = g_frameH;
                g_depthFromTarget = true;
                g_depthSeenThisFrame = true;
                g_pending = true;
                g_depthResolves++;
            }
        }
        g_rt0 = s;
        g_rt0Depth = IsFrameDepth(s);
    }
    return oSetRt(dev, index, s);
}

DWORD g_lastIni = 0;
bool g_keyDown = false;

void FrameEnd() {
    g_pending = false;
    g_depthSeenThisFrame = false;
    g_frames++;
    g_presents++;
    DWORD tick = GetTickCount();
    // how often the game resolves its depth against how often we see it present: if
    // those differ, either it draws the scene more than once a frame or a present
    // goes by a route we don't hook
    if (tick - g_lastCount > 10000) {
        if (g_lastCount) Log("last %lus: %ld presents, %ld depth resolves, %ld AO passes", (tick - g_lastCount) / 1000,
                             g_presents, g_depthResolves, g_passes);
        g_lastCount = tick;
        g_presents = g_depthResolves = g_passes = 0;
    }
    if (tick - g_lastIni > 1000) {
        g_lastIni = tick;
        LoadSettings(false);
    }
    if (g_set.toggleKey > 0 && g_set.toggleKey < 256) {
        bool down = (GetAsyncKeyState(g_set.toggleKey) & 0x8000) != 0;
        if (down && !g_keyDown) {
            g_toggledOff = !g_toggledOff;
            Log("AO %s from the toggle key", g_toggledOff ? "off" : "on");
        }
        g_keyDown = down;
    }
    if (g_frames == 600 && g_ran == 0 && !g_saviorsAo) Log("600 frames and no depth resolve found, AO isn't running");
}

using PresentFn = HRESULT(WINAPI*)(IDirect3DDevice9*, const RECT*, const RECT*, HWND, const RGNDATA*);
PresentFn oPresent;
HRESULT WINAPI HkPresent(IDirect3DDevice9* dev, const RECT* a, const RECT* b, HWND w, const RGNDATA* r) {
    FrameEnd();
    return oPresent(dev, a, b, w, r);
}

// NovaFix presents through its own swap chain, so that's the one that fires
using ScPresentFn = HRESULT(WINAPI*)(IDirect3DSwapChain9*, const RECT*, const RECT*, HWND, const RGNDATA*, DWORD);
ScPresentFn oScPresent;
HRESULT WINAPI HkScPresent(IDirect3DSwapChain9* sc, const RECT* a, const RECT* b, HWND w, const RGNDATA* r, DWORD f) {
    FrameEnd();
    return oScPresent(sc, a, b, w, r, f);
}

using ResetFn = HRESULT(WINAPI*)(IDirect3DDevice9*, D3DPRESENT_PARAMETERS*);
ResetFn oReset;
HRESULT WINAPI HkReset(IDirect3DDevice9* dev, D3DPRESENT_PARAMETERS* pp) {
    // the state block holds the game's textures too, and Reset fails while
    // anything in the default pool is still referenced
    ReleaseTargets();
    g_depth = nullptr;
    g_pending = false;
    // a plain Reset frees the game's targets, so the one we last saw bound is gone too
    g_rt0 = nullptr;
    g_rt0Depth = false;
    g_depthSeenThisFrame = false;
    HRESULT hr = oReset(dev, pp);
    if (SUCCEEDED(hr) && pp) { g_frameW = pp->BackBufferWidth; g_frameH = pp->BackBufferHeight; }
    Log("Reset %#lx", hr);
    return hr;
}

using ResetExFn = HRESULT(WINAPI*)(IDirect3DDevice9Ex*, D3DPRESENT_PARAMETERS*, D3DDISPLAYMODEEX*);
ResetExFn oResetEx;
HRESULT WINAPI HkResetEx(IDirect3DDevice9Ex* dev, D3DPRESENT_PARAMETERS* pp, D3DDISPLAYMODEEX* mode) {
    // an Ex device keeps its default pool through a reset, but the targets are
    // still sized for the old frame
    ReleaseTargets();
    g_depth = nullptr;
    g_pending = false;
    // a plain Reset frees the game's targets, so the one we last saw bound is gone too
    g_rt0 = nullptr;
    g_rt0Depth = false;
    g_depthSeenThisFrame = false;
    HRESULT hr = oResetEx(dev, pp, mode);
    if (SUCCEEDED(hr) && pp) { g_frameW = pp->BackBufferWidth; g_frameH = pp->BackBufferHeight; }
    Log("ResetEx %#lx", hr);
    return hr;
}

// the same function can sit behind more than one slot (CreateDevice on a plain and
// an Ex factory), and MinHook won't hook a target twice
std::vector<void*> g_hooked;
std::vector<void*> g_batch;   // queued since the last ApplyHooks

template <typename T>
bool Hook(void* target, void* detour, T* original, const char* name) {
    for (void* t : g_hooked) {
        if (t == target) return true;
    }
    MH_STATUS a = MH_CreateHook(target, detour, (void**)original);
    MH_STATUS b = a == MH_OK ? MH_QueueEnableHook(target) : a;
    if (b != MH_OK) Log("hook %s: %s", name, MH_StatusToString(b));
    else {
        g_hooked.push_back(target);
        g_batch.push_back(target);
    }
    return b == MH_OK;
}

// each enable freezes every thread in the game, so they're queued and go in
// together, one freeze a batch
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

bool g_deviceHooked = false;

void SetupDevice(IDirect3DDevice9* dev, const D3DPRESENT_PARAMETERS* pp, const char* how) {
    if (g_deviceHooked) return;
    g_deviceHooked = true;
    g_saviorsAo = SaviorsAoOn();
    if (g_saviorsAo) Log("Savior's Patch has its own AO on, standing down");
    if (!BuildShaders(dev)) {
        g_broken = true;
        return;
    }
    void** vt = *(void***)dev;
    if (pp) { g_frameW = pp->BackBufferWidth; g_frameH = pp->BackBufferHeight; }
    bool ok = Hook(vt[34], (void*)HkStretch, &oStretch, "StretchRect");
    ok &= Hook(vt[37], (void*)HkSetRt, &oSetRt, "SetRenderTarget");
    ok &= Hook(vt[16], (void*)HkReset, &oReset, "Reset");
    Hook(vt[17], (void*)HkPresent, &oPresent, "Present");
    IDirect3DDevice9Ex* ex = nullptr;
    if (SUCCEEDED(dev->QueryInterface(IID_IDirect3DDevice9Ex, (void**)&ex)) && ex) {
        Hook(vt[132], (void*)HkResetEx, &oResetEx, "ResetEx");
        ex->Release();
    }
    IDirect3DSwapChain9* sc = nullptr;
    if (SUCCEEDED(dev->GetSwapChain(0, &sc)) && sc) {
        Hook((*(void***)sc)[3], (void*)HkScPresent, &oScPresent, "SwapChain::Present");
        sc->Release();
    }
    ok &= ApplyHooks("device");
    Log("device from %s %ux%u msaa %d, hooks %s", how, pp ? pp->BackBufferWidth : 0, pp ? pp->BackBufferHeight : 0,
        pp ? pp->MultiSampleType : -1, ok ? "in" : "missing, AO is off");
    if (!ok) g_broken = true;
}

using CreateDeviceFn = HRESULT(WINAPI*)(IDirect3D9*, UINT, D3DDEVTYPE, HWND, DWORD, D3DPRESENT_PARAMETERS*, IDirect3DDevice9**);
CreateDeviceFn oCreateDevice;

HRESULT WINAPI HkCreateDevice(IDirect3D9* d3d, UINT a, D3DDEVTYPE t, HWND w, DWORD f, D3DPRESENT_PARAMETERS* pp,
                              IDirect3DDevice9** out) {
    HRESULT hr = oCreateDevice(d3d, a, t, w, f, pp, out);
    if (SUCCEEDED(hr) && out && *out) SetupDevice(*out, pp, "CreateDevice");
    return hr;
}

using CreateDeviceExFn = HRESULT(WINAPI*)(IDirect3D9Ex*, UINT, D3DDEVTYPE, HWND, DWORD, D3DPRESENT_PARAMETERS*,
                                          D3DDISPLAYMODEEX*, IDirect3DDevice9Ex**);
CreateDeviceExFn oCreateDeviceEx;

HRESULT WINAPI HkCreateDeviceEx(IDirect3D9Ex* d3d, UINT a, D3DDEVTYPE t, HWND w, DWORD f, D3DPRESENT_PARAMETERS* pp,
                                D3DDISPLAYMODEEX* mode, IDirect3DDevice9Ex** out) {
    HRESULT hr = oCreateDeviceEx(d3d, a, t, w, f, pp, mode, out);
    if (SUCCEEDED(hr) && out && *out) SetupDevice(*out, pp, "CreateDeviceEx");
    return hr;
}

// LR asks for a plain IDirect3D9 when Savior's Patch forces it to (ForceStdD3D9) and
// for an Ex one on its own, so both doors lead to the same device setup
void HookFactory(void** vt, bool ex) {
    Hook(vt[16], (void*)HkCreateDevice, &oCreateDevice, "CreateDevice");
    if (ex) Hook(vt[20], (void*)HkCreateDeviceEx, &oCreateDeviceEx, "CreateDeviceEx");
    ApplyHooks("factory");
}

using Create9Fn = IDirect3D9*(WINAPI*)(UINT);
Create9Fn oCreate9;

IDirect3D9* WINAPI HkCreate9(UINT sdk) {
    IDirect3D9* d3d = oCreate9(sdk);
    Log("Direct3DCreate9: %s", d3d ? "ok" : "failed");
    if (d3d) HookFactory(*(void***)d3d, false);
    return d3d;
}

using Create9ExFn = HRESULT(WINAPI*)(UINT, IDirect3D9Ex**);
Create9ExFn oCreate9Ex;

HRESULT WINAPI HkCreate9Ex(UINT sdk, IDirect3D9Ex** out) {
    HRESULT hr = oCreate9Ex(sdk, out);
    Log("Direct3DCreate9Ex: %#lx", hr);
    if (SUCCEEDED(hr) && out && *out) HookFactory(*(void***)*out, true);
    return hr;
}

} // namespace

BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID) {
    if (reason != DLL_PROCESS_ATTACH) return TRUE;
    DisableThreadLibraryCalls(module);
    wchar_t path[MAX_PATH]{};
    GetModuleFileNameW(module, path, MAX_PATH);
    g_dir = path;
    g_dir.resize(g_dir.find_last_of(L"\\/"));
    DeleteFileW((g_dir + L"\\lr-ao.log").c_str());
    LoadSettings(true);
    // hooked here rather than on a thread: the game makes its device right after add-ons load
    MH_Initialize();
    HMODULE d3d9 = GetModuleHandleW(L"d3d9.dll");
    void* create = d3d9 ? (void*)GetProcAddress(d3d9, "Direct3DCreate9") : nullptr;
    void* createEx = d3d9 ? (void*)GetProcAddress(d3d9, "Direct3DCreate9Ex") : nullptr;
    bool plain = create && Hook(create, (void*)HkCreate9, &oCreate9, "Direct3DCreate9");
    bool ex = createEx && Hook(createEx, (void*)HkCreate9Ex, &oCreate9Ex, "Direct3DCreate9Ex");
    // a batch that's only partly in still has one door open, and its log line says which
    if (plain || ex) ApplyHooks("d3d9");
    if (!plain && !ex) {
        Log("couldn't reach d3d9, AO is off");
        return TRUE;
    }
    Log("waiting on d3d9: plain %d, ex %d", plain, ex);
    // no event, no thread: the device setup finds it unclaimed and compiles itself
    g_compiled = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (HANDLE thread = g_compiled ? CreateThread(nullptr, 0, CompileEarly, nullptr, 0, nullptr) : nullptr)
        CloseHandle(thread);
    return TRUE;
}
