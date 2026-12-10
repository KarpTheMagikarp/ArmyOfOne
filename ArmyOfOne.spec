# -*- mode: python ; coding: utf-8 -*-
#
# onedir, not onefile. onefile re-extracts the whole payload to %TEMP% on every
# launch, and the payload here is mostly video, so that is a multi-second stall
# and a fresh Defender scan every single time the app opens. onedir pays that
# once, at install.
#
# build:  pyinstaller --noconfirm --clean ArmyOfOne.spec
# output: dist/ArmyOfOne/
#
# assets/manifest.json is GENERATED. run tools/build_ui_manifest.py first or
# the bundle ships whatever stale copy was lying around.

import ast
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
    VarStruct, VSVersionInfo,
)

# app.manifest already tells Windows the version, so Properties reads the same
# number rather than a second copy that drifts
with open("app.manifest", encoding="utf-8") as f:
    version = re.search(r'name="ArmyOfOne" version="([\d.]+)"', f.read()).group(1)
release = ".".join(version.split(".")[:3])
numbers = tuple(int(n) for n in version.split("."))

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "Cody Le"),
            StringStruct("FileDescription", "ArmyOfOne, the FFXIII trilogy patcher"),
            StringStruct("FileVersion", release),
            StringStruct("InternalName", "ArmyOfOne"),
            StringStruct("LegalCopyright", "Copyright (C) 2026 Cody Le, GPL-3.0"),
            StringStruct("OriginalFilename", "ArmyOfOne.exe"),
            StringStruct("ProductName", "ArmyOfOne"),
            StringStruct("ProductVersion", release),
        ])]),
        # US English, Unicode: the pair Explorer looks up the strings under
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

# the read-only payload, mirroring what patcher/paths.py:bundled_data_root()
# expects to find. these land in _internal/ next to the exe, which is what
# sys._MEIPASS points at for a onedir build.
datas = [
    ("ui", "ui"),
    ("assets", "assets"),
    ("manifests", "manifests"),
]
binaries = []

hiddenimports = [
    # pywebview picks its backend by string at runtime, so nothing imports
    # this statically and the analyser never sees it. without it the app
    # builds fine and then fails to open a window.
    "webview.platforms.edgechromium",
    # shell.py imports main lazily, inside the nxm:// branch, specifically so
    # a download handoff does not drag pywebview in. that also means the
    # analyser cannot see it.
    "main",
    # imported inside a try block in main.py's try_sso_login(), invisible to
    # static analysis for the same reason.
    "websocket",
]

# HD Models Plus's mesh edits live in modules wrb._loaded() imports by name,
# so the analyser can't follow them. Without these the exe refuses every
# recipe with "a mesh edit this can't do yet". Read off wrb's own list rather
# than collect_submodules, which can't see the repo while the spec runs and
# quietly finds nothing
def _mesh_modules():
    wrb = Path(SPECPATH) / "patcher" / "mods" / "hdmodels" / "wrb.py"
    for node in ast.parse(wrb.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "MODULES" for t in node.targets):
            return [f"patcher.mods.hdmodels.{name}" for name in ast.literal_eval(node.value)]
    raise SystemExit("wrb.py has no MODULES list for the spec to bundle")


hiddenimports += _mesh_modules()

# pywebview on windows hosts WebView2 through a WinForms control via pythonnet.
# that whole chain is loaded through clr at runtime, so it has to be collected
# wholesale rather than traced.
for package in ("webview", "clr_loader", "pythonnet"):
    try:
        # pywebview ships its own PyInstaller hook as a submodule, and collecting
        # it drags PyInstaller and setuptools into the bundle, after which a
        # runtime hook imports setuptools on every launch
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(
            package, filter_submodules=lambda name: "__pyinstaller" not in name)
    except Exception:
        # pythonnet is windows-only and clr_loader moves around between
        # releases. a missing one here is not fatal, a missing one at runtime
        # is, and the CI bundle check catches that.
        continue
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

a = Analysis(
    ["shell.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # the patching core is stdlib only, so almost nothing heavy should be
    # reachable. these are the usual stowaways that arrive through a
    # transitive import and add tens of MB for nothing.
    excludes=[
        "tkinter", "unittest", "pytest", "pydoc",
        "numpy", "PIL", "matplotlib", "scipy", "pandas",
        "flask", "jinja2", "werkzeug",
        # not distutils: PyInstaller's own hook aliases it, and an excluded name
        # can't be aliased, which fails the whole analysis
        "PyInstaller", "setuptools", "pkg_resources", "_distutils_hack",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ArmyOfOne",
    # longPathAware, asInvoker and an explicit UTF-8 active code page. the
    # first two are what let this work on a deeply nested library without
    # asking every user for elevation they mostly do not need; the third makes
    # the ANSI codepage UTF-8 on Win10 1903+, which is a second line of defence
    # behind the explicit encodings in the code.
    manifest="app.manifest",
    version=version_info,
    icon="app.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX on an unsigned binary is a reliable way to get
                        # flagged by antivirus. not worth the few MB.
    console=False,      # this is a windowed app. main.py routes every prompt
                        # through ask(), which returns None with no stdin
                        # instead of raising "lost sys.stdin".
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ArmyOfOne",
)
