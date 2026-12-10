"""
Back to vanilla: everything ArmyOfOne applied comes off through Revert, then
whatever else is modding the game beside its exe moves into a dated backup
folder in the game's top folder. Nothing is deleted. A mod someone wants back
is one move out of that folder.

Only what's beside the exe gets swept, since that's the one place the game
and its loaders pick mods up from. A mod packed into the archives by hand
can't be told apart from the game, so that's Steam's Verify.
"""

import os
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

VAULT = "ArmyOfOne backup"

# what a Steam install has beside each exe, read off real installs. Lowercase,
# since Windows doesn't care and a hand install might
SHIPPED = {
    "ffxiii": {"bink2w32.dll", "ffxiii.ico", "ffxiiiimg.exe", "sgw.dll", "steam_api.dll",
               "steam_appid.txt"},
    "ffxiii2": {"bink2w32.dll", "ffxiii2.ico", "ffxiii2img.exe", "sgw.dll", "steam_api.dll",
                "steam_appid.txt"},
    "ffxiii3": {"bink2w32.dll", "directinput.ini", "lrff13.exe", "steam_api.dll", "weiss_data"},
}

# the shapes mods and what they leave behind come in. A file that's none of
# these and not the game's stays, so a list that's missing some install's
# file can't cost anyone a working game
MODDY = {".dll", ".asi", ".ini", ".log", ".txt", ".cfg", ".json", ".toml", ".yml", ".yaml",
         ".md", ".dmp", ".fx", ".fxh", ".backup", ".bak", ".old", ".off", ".prev"}
PICTURES = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".jxr"}
# each game's data folder, which a folder really holding the game has
DATA = {"ffxiii": "white_data", "ffxiii2": "alba_data", "ffxiii3": "weiss_data"}
# the folders mods are known to use beside an exe: NovaFix's add-on folders,
# ReShade's, the ASI loaders' and NovaFix's crash dumps
MOD_DIRS = {"addons", "extra", "extras", "mods", "dll", "reshade", "reshade-shaders",
            "novafixcrashdumps", "scripts", "plugins"}
# the folders our add-ons and ReShade go in, which Revert empties and leaves
OURS_LEFT = {"addons", "reshade"}
# and in a game's top folder, only files that load or set up a mod, since
# whatever else is there could just as well be the player's own
TOP_FILES = {".dll", ".asi", ".ini", ".log", ".cfg", ".dmp", ".backup", ".bak", ".old", ".off",
             ".prev"}

README = """These were in your game folder when you hit Back to vanilla in ArmyOfOne.
They don't do anything sitting in here, since the game only loads mods from
next to its exe. If you want one back, just move it back to the spot listed
below and it'll work like before.

{listed}
"""


@dataclass
class Vanilla:
    reverted: list = field(default_factory=list)
    moved: list = field(default_factory=list)
    pictures: list = field(default_factory=list)
    stuck: list = field(default_factory=list)
    vault: Path | None = None
    album: Path | None = None
    swept: bool = False
    # why the sweep was held back on a folder that doesn't look like the game's own
    unsure: str = ""

    @property
    def ok(self) -> bool:
        return self.swept and not self.stuck and all(r.ok for r in self.reverted)

    @property
    def took_off(self) -> list:
        """
        what actually came off. The HD restore answers on every game that ever
        had the HD Project, since its backup stays, and one with nothing to put
        back didn't take anything off
        """
        from patcher.revert import HD_PATCH

        return [r for r in self.reverted if r.ok and not (r.patch_id == HD_PATCH and not r.paths)]


def album_for(manifest) -> Path:
    """Pictures\\ArmyOfOne\\<game>, wherever Windows has Pictures now"""
    from patcher.download_watch import known_folder

    base = known_folder("{33E28130-4E1E-4676-835A-98395C3BC3BB}") or Path.home() / "Pictures"
    # Lightning Returns: Final Fantasy XIII has a colon, which no folder can
    name = "".join(c for c in manifest.display_name if c not in '<>:"/\\|?*').strip()
    return base / "ArmyOfOne" / name


def exe_dir(install_dir: Path, manifest) -> Path:
    return (Path(install_dir) / manifest.executable_relative_path).parent


def _stays(entry: Path, game_id: str, top: bool) -> bool:
    name = entry.name.lower()
    if name in SHIPPED.get(game_id, ()) or name.startswith(".") or entry.name == VAULT:
        return True
    # the exe and any copy of it, untouched.exe or a .Backup an old tool left:
    # inert, and the only clean copy if something ever goes wrong with the real one
    if name.endswith(".exe") or ".exe." in name or name == "desktop.ini":
        return True
    if entry.is_dir():
        # Lightning's exe is in the game's top folder, where Steam can put
        # folders of its own (_CommonRedist on some installs), so only a folder
        # mods are known to use moves from there. XIII's and XIII-2's bin
        # ships no folders, so any folder in it is a mod's
        return top and name not in MOD_DIRS
    return entry.suffix.lower() not in (TOP_FILES if top else MODDY | PICTURES)


def leftovers(install_dir: Path, manifest) -> list:
    """what's beside the exe that a Steam install doesn't have, top level only"""
    home = exe_dir(install_dir, manifest)
    top = home.resolve() == Path(install_dir).resolve()
    try:
        return sorted(e for e in home.iterdir() if not _stays(e, manifest.game_id, top))
    except OSError:
        return []


def _linked(path) -> bool:
    """
    a symlink or a Windows junction. Either points somewhere outside the game
    folder, so it's never walked into or emptied, only moved as the link it is
    """
    isjunction = getattr(os.path, "isjunction", None)
    return os.path.islink(path) or bool(isjunction and isjunction(path))


def _walk(folder: Path):
    """everything under folder, without going through a link"""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        path = Path(entry.path)
        yield path
        if not _linked(path) and entry.is_dir(follow_symlinks=False):
            yield from _walk(path)


def screenshots(install_dir: Path, manifest) -> list:
    """
    the pictures someone took, out of what the sweep would move: beside the
    exe, where a hand installed ReShade saves them, or in a Screenshots folder,
    where ours does. Not every picture, since reshade-shaders ships Textures
    the effects need and those belong with the rest of it in the backup
    """
    home = exe_dir(install_dir, manifest)
    found = []
    for entry in leftovers(install_dir, manifest):
        if _linked(entry):
            continue
        if entry.is_file():
            if entry.suffix.lower() in PICTURES:
                found.append(entry)
            continue
        for p in _walk(entry):
            parts = {part.lower() for part in p.relative_to(home).parts[:-1]}
            if p.suffix.lower() in PICTURES and "screenshots" in parts and "textures" not in parts \
                    and not _linked(p) and p.is_file():
                found.append(p)
    return sorted(found)


def _loaders_off(install_dir: Path, manifest) -> list:
    """
    the Mods drawer's mods that sit beside the exe, HD Fonts and GUI's
    version.dll and the like, off through their own Remove. Revert leaves these
    alone since it only takes off what Apply put in, and a sweep that moved
    their files instead would leave records naming files that aren't there, so
    the drawer would list them and refuse anything else under their names
    """
    from patcher.mods import loader_mods
    from patcher.paths import undo_store_for
    from patcher.revert import RevertResult

    store = undo_store_for(install_dir)
    out = []
    for record in loader_mods.records(store):
        # a part comes off with the mod it belongs to, which Revert already did
        if record.get("part"):
            continue
        name = record["name"]
        # code patches went in from the game's folder, everything else from the exe's
        root = install_dir if record.get("nccp") else exe_dir(install_dir, manifest)
        try:
            gone = loader_mods.remove(root, store, name)
        except (loader_mods.LoaderError, OSError) as e:
            out.append(RevertResult(f"loader:{name}", name, False, str(e)))
            continue
        out.append(RevertResult(f"loader:{name}", name, bool(gone.get("ok")),
                                gone.get("error") or "taken off", [name]))
    return out


def _drop_if_empty(folder: Path) -> None:
    """
    our add-on or ReShade folder with nothing at all under it, gone. Revert takes
    our add-ons' files and leaves their folders, and moved as they are they'd
    read as somebody's mod in the backup. Only when the whole tree is empty
    folders: one with a file or a link anywhere in it moves untouched, empty
    subfolders and all, since a mod can need those to exist
    """
    if folder.name.lower() not in OURS_LEFT or _linked(folder) or not folder.is_dir():
        return
    inside = list(_walk(folder))
    if any(_linked(p) or not p.is_dir() for p in inside):
        return
    for inner in sorted(inside, key=lambda p: len(p.parts), reverse=True) + [folder]:
        try:
            # rmdir only ever takes an empty folder, so a file that turned up
            # since the look above stops it rather than going with it
            inner.rmdir()
        except OSError:
            return


def _not_the_games_folder(install_dir: Path, manifest) -> str:
    """
    a reason not to sweep, when the exe's folder might be holding more than the
    game. Steam always gives a game its own steamapps\common\<game> folder, so
    anything else is a copy somebody put somewhere by hand, and Lightning's exe
    sitting in its top folder could have another program's files beside it
    """
    install_dir = Path(install_dir)
    home = exe_dir(install_dir, manifest)
    data = DATA.get(manifest.game_id)
    steams = [p.name.lower() for p in (install_dir.parent, install_dir.parent.parent)]
    if home.parent == home or steams != ["common", "steamapps"] \
            or (data and not (install_dir / data).is_dir()):
        return ("The game isn't in its own Steam folder, so nothing else beside it was moved. "
                "Anything left over there is yours to sort out by hand.")
    return ""


def _fresh(parent: Path, stem: str) -> Path:
    """a folder that's not there yet, so two runs on one day never share one"""
    n = 1
    while True:
        there = parent / (stem if n == 1 else f"{stem} ({n})")
        if not there.exists():
            return there
        n += 1


def _free_name(folder: Path, name: str) -> Path:
    target, n = folder / name, 1
    stem, suffix = os.path.splitext(name)
    while target.exists():
        n += 1
        target = folder / f"{stem} ({n}){suffix}"
    return target


def back_to_vanilla(install_dir: Path, manifest, state_path: Path, album: Path | None = None,
                    on_line=None, today: date | None = None) -> Vanilla:
    """
    Revert first, then the sweep. A revert that couldn't finish stops it there:
    a file of ours still on disk would land in the backup folder looking like
    somebody else's mod, and the record still saying it's in would lie about it.

    `album` is where pictures go, the user's Pictures folder when they said
    keep them. None puts them in the backup folder with the rest.
    """
    from patcher.revert import revert_all

    install_dir = Path(install_dir)
    say = on_line or (lambda text: None)
    done = Vanilla()
    done.reverted = revert_all(install_dir, manifest, state_path, on_line=on_line)
    if not all(r.ok for r in done.reverted):
        return done
    done.reverted += _loaders_off(install_dir, manifest)
    if not all(r.ok for r in done.reverted):
        return done

    done.unsure = _not_the_games_folder(install_dir, manifest)
    if done.unsure:
        return done
    for entry in leftovers(install_dir, manifest):
        _drop_if_empty(entry)
    going = leftovers(install_dir, manifest)
    done.swept = True
    if not going:
        return done

    if album is not None:
        for picture in screenshots(install_dir, manifest):
            try:
                album.mkdir(parents=True, exist_ok=True)
                target = _free_name(album, picture.name)
                # Pictures is usually on C: and the game often isn't, so
                # shutil's copy then delete rather than a rename
                shutil.move(picture, target)
                done.pictures.append(target)
            except OSError:
                # one that won't move goes to the backup folder with its folder
                pass
        if done.pictures:
            done.album = album

    stamp = (today or date.today()).isoformat()
    vault = _fresh(install_dir / VAULT, stamp)
    for entry in going:
        if not os.path.lexists(entry):
            continue
        relative = entry.relative_to(install_dir)
        target = vault / relative
        # the backup is a fresh folder, so this never happens, but a move is
        # never allowed to land on top of anything if it somehow does
        if os.path.lexists(target):
            done.stuck.append(f"{entry.name}: there's already something with that name in the backup")
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # same folder tree, same drive, so this is a rename and never a copy
            os.replace(entry, target)
        except OSError as e:
            done.stuck.append(f"{entry.name}: {e.strerror or e}")
            continue
        done.moved.append(str(relative))
        say(f"[vanilla] moved {relative}")

    if done.moved:
        done.vault = vault
        listed = "\n".join(f"  {name}" for name in done.moved)
        try:
            # its own name, and "x" so it can only ever make a new file: a mod's
            # README.txt from beside Lightning's exe can be in here already
            with open(_free_name(vault, "ArmyOfOne README.txt"), "x", encoding="utf-8") as note:
                note.write(README.format(listed=listed))
        except OSError:
            pass
    return done
