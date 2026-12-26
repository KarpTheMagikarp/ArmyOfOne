"""
Registering as the handler for nxm:// links.

Without this, pressing "Mod Manager Download" on Nexus does nothing useful:
Windows looks up the protocol, finds nothing (or finds Vortex), and the whole
download handoff never reaches us. Everything built on top of that flow is
inert until the key exists.

Registration goes under HKEY_CURRENT_USER, never HKEY_LOCAL_MACHINE. HKCU
needs no elevation, which matters because this app is a portable exe that
people run straight out of a folder, and a patcher that demands admin on first
launch is a patcher a lot of people close.

The handler is NOT claimed silently or permanently:

  * if something else already owns nxm (Vortex, Mod Organizer), we leave it
    alone unless explicitly told to take over. quietly stealing a protocol
    from the mod manager someone already uses is hostile, and they would have
    no idea why their downloads stopped working.
  * unregister() puts it back, and remembers whose it was.

On Linux the same rules go through a .desktop file and xdg-mime, at the end of
this file.
"""

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from patcher.linux import ON_LINUX, appimage, host_env

PROTOCOL = "nxm"
KEY = f"Software\\Classes\\{PROTOCOL}"
# the old name, like the data folder: it holds whoever had nxm before us
BACKUP_KEY = "Software\\FFXIIITrilogyPatcher\\nxm_backup"

# marks a command as ours so we can tell "already registered" from "someone
# else owns this", without string-matching an exe path that may have moved
MARKER = "--handle-nxm"
UNAVAILABLE = "nothing here to register with"


@dataclass
class Registration:
    registered: bool
    owner: str | None = None      # the command currently handling nxm
    ours: bool = False
    error: str | None = None

    def as_dict(self) -> dict:
        return {"registered": self.registered, "ours": self.ours,
                "owner": self.owner, "error": self.error}


def available() -> bool:
    return sys.platform == "win32" or ON_LINUX and shutil.which("xdg-mime") is not None


def handler_command(executable: Path | None = None) -> str:
    """
    the command Windows runs for an nxm link.

    a frozen build points at the exe directly. a dev checkout has to go
    through the interpreter, or the registry ends up pointing at shell.py as
    though it were executable.
    """
    if getattr(sys, "frozen", False):
        target = executable or Path(sys.executable)
        return f'"{target}" {MARKER} "%1"'
    script = Path(__file__).resolve().parent.parent / "shell.py"
    return f'"{Path(sys.executable)}" "{script}" {MARKER} "%1"'


def current() -> Registration:
    """who owns nxm right now"""
    if not available():
        return Registration(registered=False, error=UNAVAILABLE)
    if ON_LINUX:
        return _linux_current()
    try:
        import winreg
    except ImportError:
        return Registration(registered=False, error="winreg unavailable")

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY + r"\shell\open\command") as key:
            command, _ = winreg.QueryValueEx(key, "")
    except FileNotFoundError:
        return Registration(registered=False)
    except OSError as e:
        return Registration(registered=False, error=str(e))

    return Registration(registered=True, owner=command, ours=MARKER in command)


def same_command(stored: str | None, wanted: str) -> bool:
    """
    whether the registry already points at this exe.

    Exact string equality is wrong: the value is a Windows path and those are
    case insensitive, so an exe launched as C:\\users\\cody\\... compares
    unequal to the C:\\Users\\Cody\\... the registry holds, and the handler
    gets rewritten on every single launch.

    Case folded unconditionally rather than through os.path.normcase, which is
    a no-op off Windows. This value is always a Windows registry command
    whatever host is asking about it, and a comparison that only works on the
    platform we cannot run tests on is not a comparison.
    """
    if not stored:
        return False
    return stored.strip().replace("/", "\\").casefold() == \
        wanted.strip().replace("/", "\\").casefold()


def register(force: bool = False, executable: Path | None = None) -> Registration:
    """
    claims nxm:// for this app.

    refuses when another tool already owns it unless force is set. someone
    with Vortex installed should have to say yes before their downloads start
    arriving somewhere else.
    """
    if not available():
        return Registration(registered=False, error=UNAVAILABLE)

    existing = current()
    if existing.registered and not existing.ours and not force:
        return Registration(registered=True, owner=existing.owner, ours=False,
                            error="another application already handles nxm links")
    if ON_LINUX:
        return _linux_register(existing)
    import winreg

    command = handler_command(executable)
    if existing.ours and same_command(existing.owner, command):
        return Registration(registered=True, owner=command, ours=True)

    try:
        # remember what was there first, so unregister can hand it back rather
        # than leaving the user with no handler at all
        if existing.registered and not existing.ours:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, BACKUP_KEY) as backup:
                winreg.SetValueEx(backup, "previous", 0, winreg.REG_SZ, existing.owner)

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:NXM Protocol")
            # the empty URL Protocol value is what tells windows this key is a
            # protocol handler at all. without it the rest is ignored.
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY + r"\shell\open\command") as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)
    except OSError as e:
        return Registration(registered=False, error=str(e))

    return Registration(registered=True, owner=command, ours=True)


def unregister() -> Registration:
    """gives the protocol back to whoever had it, or removes it entirely"""
    if not available():
        return Registration(registered=False, error=UNAVAILABLE)

    existing = current()
    if not existing.registered or not existing.ours:
        # not ours to remove
        return existing
    if ON_LINUX:
        return _linux_unregister()
    import winreg

    previous = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, BACKUP_KEY) as backup:
            previous, _ = winreg.QueryValueEx(backup, "previous")
    except (FileNotFoundError, OSError):
        pass

    try:
        if previous:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY + r"\shell\open\command") as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, previous)
            return Registration(registered=True, owner=previous, ours=False)

        for sub in (KEY + r"\shell\open\command", KEY + r"\shell\open", KEY + r"\shell", KEY):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                pass
    except OSError as e:
        return Registration(registered=False, error=str(e))
    return Registration(registered=False)


def ensure_registered(log=None) -> Registration:
    """
    called on startup. cheap, idempotent, and never fatal.

    a stale command is repaired automatically: people move a portable exe
    around, and a registry entry pointing at where it used to be is worse than
    none because the failure is silent.
    """
    if not available():
        return Registration(registered=False, error=UNAVAILABLE)

    state = current()
    if state.registered and not state.ours:
        if log:
            log.info("nxm is handled by another app, leaving it alone: %s", state.owner)
        return state

    wanted = _desktop_entry() if ON_LINUX else handler_command()
    if state.ours and (_entry_text() == wanted if ON_LINUX
                       else same_command(state.owner, wanted)):
        return state

    result = register()
    if log:
        if result.ours:
            log.info("registered as the nxm handler: %s", result.owner)
        elif result.error:
            log.warning("could not register the nxm handler: %s", result.error)
    return result


# Linux: a .desktop file that says it takes the scheme, and xdg-mime to make it
# the one that's asked. The file's name is what marks it as ours

ENTRY = "armyofone-nxm.desktop"
SCHEME = f"x-scheme-handler/{PROTOCOL}"


def _entry_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "applications" / ENTRY


def _entry_text() -> str:
    try:
        return _entry_path().read_text(encoding="utf-8")
    except OSError:
        return ""


def _quoted(word) -> str:
    """one word of an Exec line, by the desktop entry spec's own quoting"""
    out = str(word)
    for char in '\\"`$':
        out = out.replace(char, "\\" + char)
    # the file format unescapes a backslash once before Exec's rules see it,
    # and a % starts a field code
    return '"' + out.replace("\\", "\\\\").replace("%", "%%") + '"'


def _desktop_entry() -> str:
    image = appimage()
    words = [image] if image is not None else \
        [sys.executable, Path(__file__).resolve().parent.parent / "shell.py"]
    return ("[Desktop Entry]\nType=Application\nName=ArmyOfOne (Nexus downloads)\n"
            f"Exec={' '.join(_quoted(w) for w in words)} {MARKER} %u\n"
            f"MimeType={SCHEME};\nNoDisplay=true\nTerminal=false\n")


def _xdg_mime(*words) -> str:
    try:
        done = subprocess.run(["xdg-mime", *words], capture_output=True, text=True, timeout=15,
                              env=host_env())
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip()


def _previous() -> Path:
    from patcher.paths import persistent_data_root

    return persistent_data_root() / "nxm_backup.json"


def _linux_current() -> Registration:
    owner = _xdg_mime("query", "default", SCHEME)
    # its default can be left naming a file that's gone, which nothing answers
    if not owner or owner == ENTRY and not _entry_path().is_file():
        return Registration(registered=False)
    return Registration(registered=True, owner=owner, ours=owner == ENTRY)


def _linux_register(existing: Registration) -> Registration:
    try:
        if existing.registered and not existing.ours:
            _previous().parent.mkdir(parents=True, exist_ok=True)
            _previous().write_text(json.dumps({"previous": existing.owner}), encoding="utf-8")
        path = _entry_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_desktop_entry(), encoding="utf-8")
    except OSError as e:
        return Registration(registered=False, error=str(e))
    _xdg_mime("default", ENTRY, SCHEME)
    now = _linux_current()
    if not now.ours:
        now.error = "the desktop didn't take it as the handler for nxm links"
    return now


def _linux_unregister() -> Registration:
    try:
        previous = json.loads(_previous().read_text(encoding="utf-8")).get("previous")
    except (OSError, ValueError, AttributeError):
        previous = None
    try:
        _entry_path().unlink(missing_ok=True)
    except OSError as e:
        return Registration(registered=False, error=str(e))
    if previous:
        _xdg_mime("default", previous, SCHEME)
        return Registration(registered=True, owner=previous, ours=False)
    return Registration(registered=False)
