"""
The two things that differ about these games once Proton runs them.

DLLs beside the exe. Wine prefers its own copy of a system DLL over one in the
game's folder. Proton already turns that round for d3d9, which is NovaFix's
slot, and for nothing else, so a mod that's a version.dll or a dinput8.dll goes
in and never loads. The usual advice is a WINEDLLOVERRIDES line in Steam's
launch options. This writes the same thing into the game's own prefix, for the
game's exe alone, so there's nothing to paste and Steam's Play gets it too.

The shader compiler. ReShade and LR's ambient occlusion build their shaders at
startup with d3dcompiler_47, and Wine's own version of it refuses ReShade's
("Static variables cannot have both numeric and resource components"), so the
game ran and the look never came on. Steam's DirectX step puts Microsoft's
d3dcompiler_43 in each of these games' prefixes, and it has the call they use,
so a copy of that one goes beside the exe under the name they ask for.

The 4GB patch. Proton gives every 32-bit game the full 4GB itself
(PROTON_FORCE_LARGE_ADDRESS_AWARE, on unless somebody turns it off), so on
Linux the patch buys nothing, and on XIII it's a changed exe in front of a DRM
check. It stays off, and the exe stays as Steam shipped it.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from patcher import linux
from patcher.linux import ON_LINUX

OVERRIDE = "native,builtin"
MARK = "proton-overrides.json"

COMPILER = "d3dcompiler_47.dll"
# in the exe's folder, what builds a shader at startup
COMPILES = ("ReShade/d3d9.dll", "addons/lr-ao/lr_ao.asi")

HAS_4GB = ("not needed on Linux: Proton already gives the game the full 4GB, so its exe "
           "is left as Steam shipped it")


def gives_4gb() -> bool:
    return ON_LINUX


def prefix_for(install_dir, app_id) -> Path | None:
    """
    the Wine prefix Proton keeps for a game, or None before its first launch.
    Only ever the one in the game's own library: a copy of the game somewhere
    else isn't what Steam starts, and mustn't change the prefix of the one it does
    """
    install_dir = Path(install_dir)
    if not app_id or install_dir.parent.name != "common":
        return None
    prefix = install_dir.parent.parent / "compatdata" / str(app_id) / "pfx"
    return prefix if (prefix / "user.reg").is_file() else None


def in_use(prefix: Path) -> bool:
    """
    whether anything is running in a prefix. Its wineserver holds the registry
    in memory and writes the file over when the last program goes, so an edit
    made before then is lost
    """
    want = os.path.realpath(prefix)
    for pid, name in linux.processes():
        if name.endswith(".exe") or name.startswith("wineserver"):
            has = linux.process_env(pid).get("WINEPREFIX")
            if has and os.path.realpath(has) == want:
                return True
    return False


def _section(exe_name: str) -> str:
    return f"[Software\\\\Wine\\\\AppDefaults\\\\{exe_name}\\\\DllOverrides]"


def _find(text: str, exe_name: str):
    """(start, end) of the lines under this exe's section, or None"""
    head = re.search(rf"^{re.escape(_section(exe_name))}[^\n]*\n", text, re.M | re.I)
    if head is None:
        return None
    after = re.compile(r"^\[", re.M).search(text, head.end())
    return head.end(), after.start() if after else len(text)


def read_overrides(text: str, exe_name: str) -> dict:
    """dll name -> how it loads, for one exe in a user.reg"""
    spot = _find(text, exe_name)
    if spot is None:
        return {}
    return {k.lower(): v for k, v in
            re.findall(r'^"([^"]+)"="([^"]*)"', text[slice(*spot)], re.M)}


def with_overrides(text: str, exe_name: str, add=(), drop=()) -> str:
    """a user.reg with overrides put in and taken out for one exe, the rest as it was"""
    spot = _find(text, exe_name)
    if spot is None:
        if not add:
            return text
        lines = "".join(f'"{name}"="{OVERRIDE}"\n' for name in add)
        return f"{text.rstrip(chr(10))}\n\n{_section(exe_name)} {int(time.time())}\n{lines}"
    start, end = spot
    body = text[start:end]
    for name in drop:
        body = re.sub(rf'^"{re.escape(name)}"="[^"]*"\n', "", body, flags=re.M | re.I)
    lines = "".join(f'"{name}"="{OVERRIDE}"\n' for name in add)
    body = body.rstrip("\n")
    return f"{text[:start]}{body + chr(10) if body else ''}{lines}\n{text[end:]}"


def wanted(exe: Path) -> list:
    """the DLLs beside a game's exe that Wine would pass over for its own, by stem"""
    from patcher.mods.loader_mods import PROXY_NAMES

    try:
        names = {p.name.lower() for p in Path(exe).parent.iterdir() if p.is_file()}
    except OSError:
        return []
    # Proton sets d3d9 itself, in the environment, which beats the registry
    return sorted(Path(n).stem for n in names & PROXY_NAMES if n != "d3d9.dll")


def _microsofts_compiler(prefix: Path) -> bytes | None:
    """the 32-bit d3dcompiler_43 Steam's DirectX step left in a prefix, not Wine's own"""
    try:
        data = (prefix / "drive_c/windows/syswow64/d3dcompiler_43.dll").read_bytes()
    except OSError:
        return None
    # Wine writes this over the DOS stub of every DLL that's its own
    return data if data.startswith(b"MZ") and b"Wine builtin" not in data[:256] else None


def _settle_compiler(exe: Path, prefix, store) -> str:
    """the copy of it beside the exe put there while something needs it"""
    copy, ours = exe.parent / COMPILER, _said(store).get("compiler")
    if any((exe.parent / name).is_file() for name in COMPILES):
        if copy.exists() or prefix is None:
            return ""
        data = _microsofts_compiler(prefix)
        if data is None:
            return "its shaders can't be built until Steam has set up DirectX, at the first launch"
        from patcher.fileops import write_atomic

        _mark(store, compiler=hashlib.sha256(data).hexdigest())
        write_atomic(copy, data)
        return f"{COMPILER} put in, to build its shaders"
    if ours and _take_compiler(exe, store):
        return f"{COMPILER} taken out, nothing needs it"
    return ""


def _take_compiler(exe: Path, store) -> bool:
    """our copy gone, and only ours: a mod may have put its own there since"""
    copy, ours = exe.parent / COMPILER, _said(store).get("compiler")
    there = bool(ours) and copy.is_file()
    if there and hashlib.sha256(copy.read_bytes()).hexdigest() == ours:
        copy.unlink()
    else:
        there = False
    _mark(store, compiler=None)
    return there


def settle(install_dir, manifest, store) -> str:
    """
    the game's prefix told to load the DLLs beside its exe, and to stop for
    ones that have gone. Says what it did, "" for nothing to do. One the user
    set themselves is left at what they set
    """
    if not ON_LINUX:
        return ""
    exe = Path(install_dir) / manifest.executable_relative_path
    prefix = prefix_for(install_dir, manifest.steam_app_id)
    compiler = _settle_compiler(exe, prefix, store)
    return "; ".join(p for p in (compiler, _settle_overrides(exe, prefix, store)) if p)


def _settle_overrides(exe: Path, prefix, store) -> str:
    want, ours = wanted(exe), _marks(store)
    if not want and not ours:
        return ""
    if prefix is None:
        return "no Proton prefix yet, so its dll overrides go in after the first launch"
    reg = prefix / "user.reg"
    text = _read(reg)
    have = read_overrides(text, exe.name)
    add = [n for n in want if n not in have]
    drop = [n for n in ours if n not in want and have.get(n) == OVERRIDE]
    if not add and not drop:
        return ""
    if in_use(prefix):
        return "the game's prefix is in use, so its dll overrides were left for next time"
    # the mark first, so a crash between leaves something Revert still finds
    _mark(store, dlls=sorted({n for n in ours if n not in drop} | set(add)))
    _write(reg, with_overrides(text, exe.name, add, drop))
    return "; ".join(part for part in (
        f"loads {', '.join(add)} from the game's folder" if add else "",
        f"no longer overrides {', '.join(drop)}" if drop else "") if part)


def release(install_dir, manifest, store) -> list:
    """every override we put in taken back out, while it's still what we set"""
    if not ON_LINUX:
        return []
    if _said(store).get("compiler"):
        _take_compiler(Path(install_dir) / manifest.executable_relative_path, store)
    ours = _marks(store)
    if not ours:
        return []
    prefix = prefix_for(install_dir, manifest.steam_app_id)
    gone = []
    if prefix is not None:
        if in_use(prefix):
            return []
        exe = Path(manifest.executable_relative_path).name
        text = _read(prefix / "user.reg")
        have = read_overrides(text, exe)
        gone = [n for n in ours if have.get(n) == OVERRIDE]
        if gone:
            _write(prefix / "user.reg", with_overrides(text, exe, drop=gone))
    (Path(store) / MARK).unlink(missing_ok=True)
    return gone


def _read(reg: Path) -> str:
    # surrogateescape: Wine writes ASCII with \x escapes, but a byte that isn't
    # has to go back as it came. newline="" for the same reason
    with open(reg, encoding="utf-8", errors="surrogateescape", newline="") as f:
        return f.read()


def _write(reg: Path, text: str) -> None:
    from patcher.fileops import write_atomic

    write_atomic(reg, text.encode("utf-8", "surrogateescape"))


def _said(store) -> dict:
    try:
        said = json.loads((Path(store) / MARK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def _marks(store) -> list:
    return [str(n) for n in _said(store).get("dlls") or []]


def _mark(store, **news) -> None:
    """what of this is ours, for Revert. The file goes when nothing is"""
    said = {k: v for k, v in {**_said(store), **news}.items() if v}
    if not said:
        (Path(store) / MARK).unlink(missing_ok=True)
        return
    Path(store).mkdir(parents=True, exist_ok=True)
    (Path(store) / MARK).write_text(json.dumps(said), encoding="utf-8")


# a mod's own Windows programs

class NoWine(OSError):
    """a mod's .exe has to run and there's nothing here to run it with"""

    def __init__(self):
        super().__init__("it's a Windows program, and running it here needs Wine. Install wine "
                         "from your distribution, or any Proton in Steam, and try again")

    def __str__(self):
        return self.args[0]


def wine() -> str | None:
    """a Wine to run tools with: the system's, else the newest Proton Steam has"""
    from patcher.app import detect_steam_library_paths
    from patcher.steam_locator import steam_roots

    found = shutil.which("wine")
    if found:
        return found
    spots = []
    for library in detect_steam_library_paths():
        spots += library.glob("steamapps/common/Proton*/files/bin/wine")
    for root in (*steam_roots(), Path("/usr/share/steam")):
        spots += root.glob("compatibilitytools.d/*/files/bin/wine")
    spots = [p for p in spots if os.access(p, os.X_OK)]
    return str(max(spots, key=lambda p: p.stat().st_mtime)) if spots else None


def is_windows_program(exe) -> bool:
    try:
        with open(exe, "rb") as f:
            return f.read(2) == b"MZ"
    except OSError:
        return False


def windows_path(arg: str) -> str:
    """
    an argument with a path of this system's in it, as Wine spells it. A tool
    that looks for the last backslash to find a folder doesn't find one in
    /home/..., and one that takes /x for a switch takes that for one
    """
    hit = re.match(r"^([^/]*?)(/[^/]+/.*)$", arg, re.S)
    if not hit or not os.path.isdir("/" + hit.group(2).split("/")[1]):
        return arg
    return f"{hit.group(1)}Z:{hit.group(2)}".replace("/", "\\")


def unix_paths(text: str) -> str:
    """what a tool printed, with Z:\\home\\... back as this system spells it"""
    return re.sub(r"\b[Zz]:(\\[^\s'\"]*)", lambda hit: hit.group(1).replace("\\", "/"), text)


def tool_command(command: list, env: dict | None = None) -> tuple:
    """
    (argv, environment) to run a program with. Only a real Windows one on
    Linux changes. It gets a prefix of this app's own, never a game's
    """
    if not ON_LINUX or not is_windows_program(command[0]):
        return command, env
    runner = wine()
    if runner is None:
        raise NoWine()
    base = {k: v for k, v in (linux.host_env() if env is None else env).items()
            if k not in linux.OURS}
    base.update(WINEPREFIX=str(tool_prefix()), WINEDEBUG="-all",
                # no browser, no menu entries, nobody asked for either
                WINEDLLOVERRIDES="winemenubuilder.exe=d;mshtml=d")
    _made(runner, base)
    return [runner, windows_path(str(command[0])), *(windows_path(str(a)) for a in command[1:])], base


def tool_prefix() -> Path:
    from patcher.paths import persistent_data_root

    return persistent_data_root() / "wine"


def _made(runner: str, env: dict) -> None:
    """the prefix built on its own the first time, so no tool's output or clock has that in it"""
    prefix = Path(env["WINEPREFIX"])
    if (prefix / "system.reg").is_file():
        return
    prefix.mkdir(parents=True, exist_ok=True)
    subprocess.run([runner, "wineboot", "-u"], timeout=300, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   # mscoree off for this only: with it on, Wine stops to offer Mono
                   env={**env, "WINEDLLOVERRIDES": env["WINEDLLOVERRIDES"] + ";mscoree=d"})
