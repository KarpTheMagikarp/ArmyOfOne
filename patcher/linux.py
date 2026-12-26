"""
What the desktop is asked for on Linux, where Windows has an API for it: the
running games, the user's folders, opening things, a message with no terminal.

Everything here is best effort and says None, [] or False when it can't tell,
the same answers its Windows counterparts give.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ON_LINUX = sys.platform.startswith("linux")

# what the AppImage's own runtime sets for itself. Steam started from here
# would hand them to every game after it, and a host program would load our
# python or Qt instead of its own
OURS = ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "PYTHONHOME", "PYTHONPATH",
        "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "QT_API", "QT_QPA_PLATFORMTHEME",
        "QTWEBENGINE_CHROMIUM_FLAGS", "QTWEBENGINE_DISABLE_SANDBOX",
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS")


def appimage() -> Path | None:
    """
    the .AppImage file this is running out of, or None. APPIMAGE alone isn't
    proof: a terminal that is itself an AppImage hands its own down
    """
    file, mount = os.environ.get("APPIMAGE"), os.environ.get("APPDIR")
    if not file or not mount:
        return None
    try:
        here = Path(__file__).resolve()
        return Path(file) if Path(mount).resolve() in here.parents else None
    except OSError:
        return None


def host_env() -> dict:
    """the environment for a program of the host's, without what's ours"""
    env = {k: v for k, v in os.environ.items() if k not in OURS}
    # AppRun put this aside when it added libraries the system didn't have
    before = env.pop("ARMYOFONE_LD_LIBRARY_PATH", None)
    if before:
        env["LD_LIBRARY_PATH"] = before
    elif before is not None:
        env.pop("LD_LIBRARY_PATH", None)
    return env


def _start(argv: list) -> None:
    """a program of its own, that outlives this one and doesn't write to its terminal"""
    subprocess.Popen(argv, env=host_env(), start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def open_steam(uri: str) -> None:
    """
    a steam:// address handed to Steam. Its own command first, since xdg-open
    goes by whatever the desktop has registered; then the Flatpak's; then
    xdg-open. OSError when there's none of them
    """
    if shutil.which("steam"):
        return _start(["steam", uri])
    if shutil.which("flatpak") and (Path.home() / ".var/app/com.valvesoftware.Steam").is_dir():
        return _start(["flatpak", "run", "com.valvesoftware.Steam", uri])
    if shutil.which("xdg-open"):
        return _start(["xdg-open", uri])
    raise OSError("there's no steam command on this system")


def example_path() -> str:
    """a game folder the way this system writes one, for a message to show"""
    return "/path/to/the/game" if ON_LINUX else r"C:\path\to\the\game"


def user_dir(name: str) -> Path | None:
    """
    one of the desktop's own folders, DOWNLOAD or PICTURES, where
    user-dirs.dirs says it is. They're translated and movable, so ~/Downloads
    is a guess on a machine that isn't in English
    """
    config = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    try:
        text = (Path(config) / "user-dirs.dirs").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    hit = re.search(rf'^\s*XDG_{name}_DIR="(.*)"\s*$', text, re.M)
    if not hit:
        return None
    found = Path(hit.group(1).replace("$HOME", str(Path.home())))
    # pointed at the home folder itself is how it spells "there isn't one"
    return found if found.is_absolute() and found != Path.home() else None


def notify(message: str) -> bool:
    """a message for someone with no terminal open to read one in"""
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False
    for argv in (["kdialog", "--title", "ArmyOfOne", "--msgbox", message],
                 ["zenity", "--info", "--no-markup", "--title=ArmyOfOne", f"--text={message}"],
                 ["notify-send", "--app-name=ArmyOfOne", "ArmyOfOne", message]):
        if shutil.which(argv[0]):
            try:
                _start(argv)
                return True
            except OSError:
                continue
    return False


# what's running

def processes() -> list:
    """
    (pid, exe name lowercased) for every process, a game under Proton by its
    Windows name. Wine writes the Windows command line over the process's own,
    so argv[0] is Z:\\...\\ffxiiiimg.exe
    """
    found = []
    try:
        pids = [int(name) for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        return []
    for pid in pids:
        first = _argv0(pid)
        if first:
            found.append((pid, re.split(r"[\\/]", first)[-1].lower()))
    return found


def _argv0(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace")


def process_env(pid: int) -> dict:
    """a process's environment as it was started, {} when it isn't ours to read"""
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return {}
    pairs = (item.split(b"=", 1) for item in raw.split(b"\0") if b"=" in item)
    return {k.decode("utf-8", "replace"): v.decode("utf-8", "replace") for k, v in pairs}


def image_path(pid: int) -> str | None:
    """
    the file on disk a process was started from, or None. For one under Wine
    that's its Windows path put back through its prefix's drive letters
    """
    first = _argv0(pid)
    drive = re.match(r"^([A-Za-z]):[\\/](.*)$", first, re.S)
    if not drive:
        try:
            return os.readlink(f"/proc/{pid}/exe")
        except OSError:
            return None
    letter, rest = drive.group(1).lower(), drive.group(2).replace("\\", "/")
    prefix = process_env(pid).get("WINEPREFIX")
    if prefix:
        base = Path(prefix) / "dosdevices" / f"{letter}:"
        if base.exists():
            return os.path.realpath(base / rest)
    return f"/{rest}" if letter == "z" else None


# what there is to draw with

def video_memory_gb() -> float | None:
    """the largest GPU's own memory in GB, or None"""
    best = 0
    # amdgpu says it in sysfs
    for spot in Path("/sys/class/drm").glob("card[0-9]*/device/mem_info_vram_total"):
        try:
            best = max(best, int(spot.read_text()))
        except (OSError, ValueError):
            continue
    if Path("/proc/driver/nvidia").is_dir() and shutil.which("nvidia-smi"):
        try:
            said = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, env=host_env()).stdout
            best = max([best, *(int(n) << 20 for n in re.findall(r"^\s*(\d+)\s*$", said, re.M))])
        except (OSError, subprocess.SubprocessError):
            pass
    return best / (1 << 30) if best else None


def desktop_width() -> int | None:
    """the widest connected display's own width, or None"""
    widths = []
    for card in Path("/sys/class/drm").glob("card*-*"):
        try:
            if (card / "status").read_text().strip() != "connected":
                continue
            # the first mode listed is the panel's own
            widths.append(int((card / "modes").read_text().split("x", 1)[0]))
        except (OSError, ValueError):
            continue
    return max(widths) if widths else None


def sandbox_blocked() -> bool:
    """
    whether this system stops Chromium building its sandbox, which it answers
    by not starting. Ubuntu 24.04 does it to anything without an AppArmor
    profile, and an AppImage can't have one
    """
    def reads(path: str) -> str:
        try:
            return Path(path).read_text().strip()
        except OSError:
            return ""
    return reads("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") == "1" \
        or reads("/proc/sys/kernel/unprivileged_userns_clone") == "0" \
        or reads("/proc/sys/user/max_user_namespaces") == "0" \
        or hasattr(os, "geteuid") and os.geteuid() == 0
