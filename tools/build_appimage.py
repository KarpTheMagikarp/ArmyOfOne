"""
Builds the Linux AppImage: a Python of its own, Qt for the window, and the
app's source, in one file.

    python tools/build_ui_manifest.py
    python tools/build_appimage.py          # dist/ArmyOfOne-x86_64.AppImage

Not PyInstaller, which collects the build machine's own libraries and ties the
result to a glibc as new as that machine's. Everything here is a prebuilt
binary made for old systems, so what it needs is the same wherever it's built:
glibc 2.34, from 2021.

Every download is pinned by sha256 and kept in build/appimage/downloads. Needs
ar, tar with zstd, and ldd. Nothing is installed on the system.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PACKAGING = REPO / "packaging" / "linux"
WORK = REPO / "build" / "appimage"
APPDIR = WORK / "ArmyOfOne.AppDir"
OUTPUT = REPO / "dist" / "ArmyOfOne-x86_64.AppImage"

GITHUB = "https://github.com/"
PYTHON = (GITHUB + "astral-sh/python-build-standalone/releases/download/20261215/"
          "cpython-3.12.16%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz",
          "482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad")
APPIMAGETOOL = (GITHUB + "AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage",
                "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0")
# the part that mounts the AppImage. Static, so it needs no libfuse2
RUNTIME = (GITHUB + "AppImage/type2-runtime/releases/download/20251108/runtime-x86_64",
           "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d")

# libraries Qt needs that a desktop can be without, from Ubuntu 22.04 for its
# old glibc. By the name Qt asks for; AppRun only adds the ones that are missing
UBUNTU = "https://archive.ubuntu.com/ubuntu/pool/"
LIBRARIES = {
    "libxcb-cursor.so.0": [
        ("universe/x/xcb-util-cursor/libxcb-cursor0_0.1.1-4ubuntu1_amd64.deb",
         "c9b5d1ad4af57397b1bd77e0a92750e34419def134c0282a0836ae9efc07cf64")],
    "libxcb-icccm.so.4": [
        ("main/x/xcb-util-wm/libxcb-icccm4_0.4.1-1.1build2_amd64.deb",
         "4dfe14a0ce681b823b740dabb3de84b3ce0958c9a404af61823b11f64047b0ef")],
    "libxcb-image.so.0": [
        ("main/x/xcb-util-image/libxcb-image0_0.4.0-2_amd64.deb",
         "b52babc3b4f2aa5241cac3a7888ce3b37d25a7f18867cae180e8cd11ec945cb9")],
    "libxcb-keysyms.so.1": [
        ("main/x/xcb-util-keysyms/libxcb-keysyms1_0.4.0-1build3_amd64.deb",
         "1d62f96a793cc1aa0df860de3f7d83edea2fa461d97e2b3d4d7f7e7a10e55f42")],
    "libxcb-render-util.so.0": [
        ("main/x/xcb-util-renderutil/libxcb-render-util0_0.3.9-1build3_amd64.deb",
         "f87659a2369430ed2acb1cdae54a06fa9d60727a6545594e213173ddb4377727")],
    "libxcb-util.so.1": [
        ("main/x/xcb-util/libxcb-util1_0.4.0-1build2_amd64.deb",
         "237d51a378b93c1669ff193084ebeb6422fe1e2ea96c2e9a0099eac40992a345")],
    "libxcb-xkb.so.1": [
        ("main/libx/libxcb/libxcb-xkb1_1.14-3ubuntu3_amd64.deb",
         "4cf69af3ff6a60b63f9f6ea6e7d27471114c6bcbcf3f981f7b88f361029e5eb8")],
    "libxkbcommon.so.0": [
        ("main/libx/libxkbcommon/libxkbcommon0_1.4.0-1_amd64.deb",
         "a0470edb237d52b71ad41f755c043164abed01423585ed5ea19525b3baaf84f7")],
    "libxkbcommon-x11.so.0": [
        ("main/libx/libxkbcommon/libxkbcommon-x11-0_1.4.0-1_amd64.deb",
         "e29c40fab6e0f055218aee4c7e60cd61ea82283229d7ac7ac02e226e92a5b0d5")],
    "libxkbfile.so.1": [
        ("main/libx/libxkbfile/libxkbfile1_1.1.0-1build3_amd64.deb",
         "89ceb4a9420dd9f1f89c0488abc0002f55ddefaaa2209ccad8c3b3e3c9e21743")],
    "libnss3.so": [
        ("main/n/nss/libnss3_3.68.2-0ubuntu1_amd64.deb",
         "dd889ee325e83ac876d4a5c4eaf3203dba66ab350e8bf034cd1fe2a1cecf4825")],
    "libnspr4.so": [
        ("main/n/nspr/libnspr4_4.32-3build1_amd64.deb",
         "a65bb54efa29c688b4b5a2a2256cec4a0d49c0de07d2269b6011b961dbff0795")],
}

# the Qt modules pywebview's Qt window imports. Their libraries and those
# libraries' own are followed from here, and the rest of PySide6 is left out
QT_MODULES = ("QtCore", "QtGui", "QtWidgets", "QtNetwork", "QtPrintSupport",
              "QtWebChannel", "QtWebEngineCore", "QtWebEngineWidgets")
QT_PLUGINS = ("egldeviceintegrations", "iconengines", "imageformats", "networkinformation",
              "platforminputcontexts", "platforms", "platformthemes", "tls",
              "wayland-decoration-client", "wayland-graphics-integration-client",
              "wayland-shell-integration", "xcbglintegrations")

# the app itself. app.manifest is where the version is read from
APP = ("shell.py", "main.py", "app.ico", "app.manifest", "LICENSE",
       "patcher", "ui", "assets", "manifests")


def fetch(url: str, sha256: str) -> Path:
    """a pinned download, once"""
    target = WORK / "downloads" / url.rsplit("/", 1)[1]
    if not target.is_file():
        print(f"downloading {target.name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        with urllib.request.urlopen(url, timeout=60) as response, open(part, "wb") as out:
            shutil.copyfileobj(response, out)
        part.replace(target)
    found = hashlib.sha256(target.read_bytes()).hexdigest()
    if found != sha256:
        target.unlink()
        raise SystemExit(f"{target.name} is {found}, not the {sha256} it's pinned to")
    return target


def run(*argv, **kw):
    return subprocess.run([str(a) for a in argv], check=True, **kw)


def add_python() -> Path:
    """Python and the wheels. Returns its site-packages"""
    run("tar", "-xf", fetch(*PYTHON), "-C", APPDIR)
    python = APPDIR / "python"
    interpreter = python / "bin" / "python3.12"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PIP_"))}
    run(interpreter, "-m", "pip", "install", "--no-deps", "--require-hashes", "--only-binary=:all:",
        # the one with no wheel: a single Python file
        "--no-binary=proxy-tools", "--no-compile", "--disable-pip-version-check", "--quiet", "--cache-dir", WORK / "pip",
        "-r", PACKAGING / "requirements.txt", env=env)
    lib = python / "lib" / "python3.12"
    site = lib / "site-packages"
    # building and testing Python, Tk, and pip now that it's done its part
    for gone in ("ensurepip", "idlelib", "lib2to3", "test", "tkinter", "turtledemo",
                 "site-packages/pip", *(p.name for p in lib.glob("config-3.12-*"))):
        shutil.rmtree(lib / gone, ignore_errors=True)
    for info in site.glob("pip-*.dist-info"):
        shutil.rmtree(info)
    for pattern in ("lib/libtcl*", "lib/libtk*", "lib/tcl*", "lib/tk*", "lib/itcl*",
                    "lib/thread*", "lib/pkgconfig", "lib/python3.12/lib-dynload/_tkinter*",
                    "include", "share"):
        for path in python.glob(pattern):
            shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
    for script in (python / "bin").iterdir():
        if not script.name.startswith("python3.12") or script.name.endswith("-config"):
            script.unlink()
    return site


def needs(binary: Path) -> list:
    """(name, where it was found or None) of every library a binary loads"""
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    said = subprocess.run(["ldd", str(binary)], capture_output=True, text=True, env=env).stdout
    return [(name, None if where == "not found" else Path(where).resolve())
            for name, where in re.findall(r"^\s*(\S+) => (not found|/\S+)", said, re.M)]


def trim_qt(site: Path) -> set:
    """
    everything in PySide6 the window doesn't load, removed. Returns the names
    of the libraries it expects the system to have
    """
    qt = site / "PySide6"
    home = qt.resolve()
    modules = [next(qt.glob(f"{name}.*.so")) for name in QT_MODULES]
    plugins = [p for kind in QT_PLUGINS for p in (qt / "Qt" / "plugins" / kind).glob("*.so")]
    process = qt / "Qt" / "libexec" / "QtWebEngineProcess"

    # plugins last, and one whose own libraries nothing else wanted goes (a
    # virtual keyboard brings all of QML with it)
    keep, system = set(), set()

    def follow(binary):
        for name, where in needs(binary):
            if where is not None and home in where.parents:
                keep.add(where)
            elif where is None or site.resolve() not in where.parents:
                system.add(name)

    for binary in (*modules, process):
        follow(binary)
    for lib in (qt / "Qt" / "lib").glob("libQt6*.so*"):
        # what the two display plugins bring is needed too
        if re.match(r"libQt6(XcbQpa|WaylandClient|WaylandEglClientHwIntegration|EglFSDeviceIntegration)\.", lib.name):
            follow(lib)
            keep.add(lib.resolve())
    kept_plugins = set()
    for plugin in plugins:
        # the build machine may have a Qt too, and a user's machine may not
        ours = {where for name, where in needs(plugin)
                if where is not None and (home in where.parents or name.startswith("libQt6"))}
        if ours <= keep:
            kept_plugins.add(plugin)
            follow(plugin)
        else:
            print(f"  left out {plugin.parent.name}/{plugin.name}")

    wanted = {p.resolve() for p in (*modules, process, *kept_plugins)} | keep
    resources = qt / "Qt" / "resources"
    locales = qt / "Qt" / "translations" / "qtwebengine_locales"
    for path in sorted(qt.rglob("*"), reverse=True):
        if path.is_dir() and not path.is_symlink():
            if not any(path.iterdir()):
                path.rmdir()
            continue
        if path.resolve() in wanted:
            continue
        if path.parent == resources and ".debug." not in path.name:
            continue
        # Chromium's own strings. The app's are English, and so are Qt's few
        if path.parent == locales and path.name == "en-US.pak":
            continue
        if path.parent == qt and path.name in ("__init__.py", "_config.py", "_git_pyside_version.py"):
            continue
        if path.parent.name == "libexec" and path.name == "qt.conf":
            continue
        path.unlink()
    return system


def add_libraries() -> None:
    """each fallback library in a folder named after it, for AppRun to add by itself"""
    for name, debs in LIBRARIES.items():
        folder = APPDIR / "lib" / name
        folder.mkdir(parents=True)
        for path, sha256 in debs:
            unpacked = WORK / "deb"
            shutil.rmtree(unpacked, ignore_errors=True)
            unpacked.mkdir()
            deb = fetch(UBUNTU + path, sha256)
            run("ar", "x", deb, cwd=unpacked)
            data = next(unpacked.glob("data.tar*"))
            run("tar", "-xf", data, "-C", unpacked)
            shutil.copytree(unpacked / "usr" / "lib" / "x86_64-linux-gnu", folder,
                            symlinks=True, dirs_exist_ok=True)
            for notice in unpacked.glob("usr/share/doc/*/copyright"):
                shutil.copy2(notice, folder / f"copyright-{notice.parent.name}")
            shutil.rmtree(unpacked)
        if not (folder / name).exists():
            raise SystemExit(f"{debs[0][0]} doesn't have {name}")


def add_app(interpreter: Path) -> None:
    app = APPDIR / "app"
    app.mkdir()
    if not (REPO / "assets" / "manifest.json").is_file():
        raise SystemExit("no assets/manifest.json. Run tools/build_ui_manifest.py first")
    for name in APP:
        source = REPO / name
        if source.is_dir():
            shutil.copytree(source, app / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(source, app / name)
    run(sys.executable, REPO / "tools" / "check_bundle.py", app)
    # the mount is read only, so Python can't keep its own .pyc files and would
    # compile everything at every launch. By hash, since squashfs times differ
    run(interpreter, "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash",
        "-s", APPDIR, app, APPDIR / "python" / "lib" / "python3.12", stdout=subprocess.DEVNULL)


def add_desktop_files() -> None:
    shutil.copy2(PACKAGING / "AppRun", APPDIR / "AppRun")
    (APPDIR / "AppRun").chmod(0o755)
    shutil.copy2(PACKAGING / "armyofone.desktop", APPDIR / "armyofone.desktop")
    # the largest picture in an .ico is a PNG as it stands
    ico = (REPO / "app.ico").read_bytes()
    entries = [ico[6 + 16 * i:22 + 16 * i] for i in range(int.from_bytes(ico[4:6], "little"))]
    size, start = max((int.from_bytes(e[8:12], "little"), int.from_bytes(e[12:16], "little"))
                      for e in entries)
    png = ico[start:start + size]
    if not png.startswith(b"\x89PNG"):
        raise SystemExit("app.ico's largest picture isn't a PNG")
    (APPDIR / "armyofone.png").write_bytes(png)
    (APPDIR / ".DirIcon").write_bytes(png)


def newest_glibc() -> tuple:
    """the newest glibc anything in the AppDir asks for"""
    newest = (0, 0)
    for path in APPDIR.rglob("*"):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            if data.startswith(b"\x7fELF"):
                newest = max([newest, *((int(a), int(b)) for a, b in
                                        re.findall(rb"\0GLIBC_(\d+)\.(\d+)", data))])
    return newest


def version() -> str:
    text = (REPO / "app.manifest").read_text(encoding="utf-8")
    return ".".join(re.search(r'name="ArmyOfOne" version="([\d.]+)"', text).group(1).split(".")[:3])


def main() -> None:
    ap = argparse.ArgumentParser(description="build the Linux AppImage")
    ap.add_argument("--fast", action="store_true", help="compress less, for a build to try out")
    args = ap.parse_args()

    shutil.rmtree(APPDIR, ignore_errors=True)
    APPDIR.mkdir(parents=True)
    print("python and the wheels")
    site = add_python()
    print("trimming Qt")
    system = trim_qt(site)
    print(f"  from the system: {' '.join(sorted(system))}")
    print("fallback libraries")
    add_libraries()
    print("the app")
    add_app(APPDIR / "python" / "bin" / "python3.12")
    add_desktop_files()

    glibc = newest_glibc()
    print(f"needs glibc {glibc[0]}.{glibc[1]}")
    if glibc > (2, 34):
        raise SystemExit("newer than the 2.34 this promises")

    tool = fetch(*APPIMAGETOOL)
    tool.chmod(0o755)
    OUTPUT.parent.mkdir(exist_ok=True)
    env = {**os.environ, "ARCH": "x86_64", "VERSION": version(),
           # so building it doesn't need FUSE
           "APPIMAGE_EXTRACT_AND_RUN": "1"}
    run(tool, "--no-appstream", "--comp", "zstd", "--mksquashfs-opt", "-Xcompression-level",
        "--mksquashfs-opt", "3" if args.fast else "19", "--runtime-file", fetch(*RUNTIME),
        APPDIR, OUTPUT, env=env)
    print(f"{OUTPUT.relative_to(REPO)}: {OUTPUT.stat().st_size / 1e6:.0f} MB, "
          f"sha256 {hashlib.sha256(OUTPUT.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
