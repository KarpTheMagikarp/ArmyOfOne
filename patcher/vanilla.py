"""
Back to vanilla: everything ArmyOfOne applied comes off through Revert, then
whatever else is modding the game beside its exe moves into a dated backup
folder in the game's top folder. Nothing is deleted. A mod someone wants back
is one move out of that folder.

Only what's beside the exe gets swept, since that's the one place the game
and its loaders pick mods up from. A mod packed into the archives by hand
can't be told apart from the game, so that's Steam's Verify.
"""

import errno
import os
import shutil
import stat
import sys
import time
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
         ".md", ".dmp", ".fx", ".fxh", ".backup", ".bak", ".old", ".off", ".prev",
         ".addon", ".addon32", ".addon64"}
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
# ReShade add-ons are dlls under another name, and load from beside the exe the same way
TOP_FILES = {".dll", ".asi", ".ini", ".log", ".cfg", ".dmp", ".backup", ".bak", ".old", ".off",
             ".prev", ".addon", ".addon32", ".addon64"}

README = """These were in your game folder when you hit Back to vanilla in ArmyOfOne.
They don't do anything sitting in here, since the game only loads mods from
next to its exe. If you want one back, just move it back to the spot listed
below and it'll work like before.

This folder is inside the game's folder, so if you ever uninstall or delete
the game, copy it somewhere else first or it goes with the game.

{listed}
"""


CUT_OFF = """Back to vanilla got cut off while it was moving these, so anything listed
below that isn't in here is still in your game folder. Running it again
finishes the job.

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
    # screenshots that couldn't get into Pictures, so went with the backup, and
    # whether that was Windows refusing the folder, Controlled folder access mostly
    pictures_stayed: int = 0
    pictures_blocked: bool = False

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


def album_for(manifest) -> Path | None:
    """
    Pictures\\ArmyOfOne\\<game>, wherever Windows has Pictures now. None when
    Windows can't say: with OneDrive's backup on, ~\\Pictures can be a folder
    the player's Pictures doesn't even show, so it's never guessed at there
    """
    from patcher.download_watch import KF_FLAG_CREATE, known_folder

    base = known_folder("{33E28130-4E1E-4676-835A-98395C3BC3BB}", KF_FLAG_CREATE)
    if base is None:
        if sys.platform == "win32":
            return None
        from patcher.linux import ON_LINUX, user_dir

        base = (user_dir("PICTURES") if ON_LINUX else None) or Path.home() / "Pictures"
    # Lightning Returns: Final Fantasy XIII has a colon, which no folder can
    name = "".join(c for c in manifest.display_name if c not in '<>:"/\\|?*').strip()
    return base / "ArmyOfOne" / name


def exe_dir(install_dir: Path, manifest) -> Path:
    return (Path(install_dir) / manifest.executable_relative_path).parent


# what ArmyOfOne keeps beside its own exe, in portable mode or not
OURS = {"_internal", "portable.txt", "nexus_config.json", "install_paths.json", "patcher.log",
        "patcher.log.1", "patcher.log.2", "runs", "deps", "downloads", "webview2"}


def _holds_us(entry: Path) -> bool:
    """ArmyOfOne itself unzipped beside the game's exe, which it can't move out from under itself"""
    if not getattr(sys, "frozen", False):
        return False
    try:
        here, there = Path(sys.executable).resolve().parent, entry.resolve()
    except OSError:
        return True
    # "Extract here" straight into bin puts its own files loose beside the game's
    if there.parent == here and entry.name.lower() in OURS:
        return True
    return here == there or there in here.parents


def _stays(entry: Path, game_id: str, top: bool) -> bool:
    name = entry.name.lower()
    if name in SHIPPED.get(game_id, ()) or name.startswith(".") or entry.name == VAULT:
        return True
    if _holds_us(entry):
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


def _top(install_dir: Path, manifest) -> bool:
    """the exe sitting in the game's top folder, Lightning's way"""
    return exe_dir(install_dir, manifest).resolve() == Path(install_dir).resolve()


def leftovers(install_dir: Path, manifest) -> list:
    """what's beside the exe that a Steam install doesn't have, top level only"""
    home = exe_dir(install_dir, manifest)
    top = _top(install_dir, manifest)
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
    # Lightning's exe is in its top folder, where nothing but mod files gets
    # swept, so ReShade's shots beside it are picked out by the name ReShade
    # gives them, the exe's own followed by the date
    if _top(install_dir, manifest):
        stem = Path(manifest.executable_relative_path).stem.lower() + " "
        try:
            found += [p for p in home.iterdir() if p.suffix.lower() in PICTURES
                      and p.name.lower().startswith(stem) and not _linked(p) and p.is_file()]
        except OSError:
            pass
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


def _flag_off(install_dir: Path, manifest) -> list:
    """
    the 4GB flag when something before us set it. Apply only records what it
    flipped, so an exe that came in flagged never comes off through Revert, and
    on XIII that's worse than untidy: the shim that covered the flag for Steam
    just came off, so a flag left on is a game that won't launch
    """
    from patcher.engine import resolve_target_path, unpatch_exe
    from patcher.patch_ops import identify_xiii_build, is_laa_enabled
    from patcher.revert import RevertResult

    patch = next((p for p in manifest.patches if p.operation == "flip_laa_flag"), None)
    if patch is None:
        return []
    target = resolve_target_path(install_dir, manifest, patch)
    try:
        data = target.read_bytes()
        if not is_laa_enabled(data):
            return []
        # the community exe has no DRM and isn't Steam's file, so there's no vanilla to go back to
        if manifest.game_id == "ffxiii" and identify_xiii_build(data).get("safe_to_edit"):
            return []
        how = unpatch_exe(target, patch.required_backup_filename, data)
    except FileNotFoundError:
        return []
    except ValueError:
        # not a PE we can read, so not ours to touch either
        return []
    except OSError as e:
        return [RevertResult(patch.id, patch.label, False, _why(e, target))]
    return [RevertResult(patch.id, patch.label, True,
                         f"was already on from before ArmyOfOne, so it came off too ({how}). "
                         "If another tool changed the exe in other ways, a verify in Steam "
                         "puts the rest back", [target.name])]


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
    game. Steam always gives a game its own steamapps\\common\\<game> folder, so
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


def _why(e: OSError, target: Path) -> str:
    """what a failed move comes down to, in words a player can act on"""
    code = getattr(e, "winerror", None)
    if code == 17 or e.errno == errno.EXDEV:
        return "it's on a different drive from the game's folder, so it was left where it is"
    if code in (5, 32, 33) or isinstance(e, PermissionError):
        return "something's using it right now. Close whatever has it open, then run Back to vanilla again"
    if code in (3, 206) or e.errno == errno.ENAMETOOLONG:
        return "the path would be too long for Windows, so it was left where it is"
    return e.strerror or str(e)


# Windows' 260 character limit with its terminating null, which a home PC
# without LongPathsEnabled still holds every path to
LONGEST = 259


def _wlen(path) -> int:
    """the length Windows counts, in UTF-16 units: an emoji is two of them"""
    return len(str(path).encode("utf-16-le")) // 2


def _move(entry: Path, target: Path) -> None:
    """
    a rename, never a copy: the backup's on the game's own drive. Retried like
    every other rename in here, since antivirus looking at a dll Revert just
    wrote holds it for a moment
    """
    from patcher.fileops import RENAME_WAITS

    # a folder's rename goes through whatever's inside it, and a file that ends
    # up past the limit is one Explorer can't open, copy out or delete
    deepest = _wlen(entry)
    if entry.is_dir() and not _linked(entry):
        deepest = max((_wlen(p) for p in _walk(entry)), default=deepest)
    if _wlen(target) + deepest - _wlen(entry) >= LONGEST:
        raise OSError(errno.ENAMETOOLONG, "the path is too long", str(target))
    for wait in RENAME_WAITS:
        try:
            os.replace(entry, target)
            return
        except PermissionError:
            time.sleep(wait)
    os.replace(entry, target)


def _other_drive(e: OSError) -> bool:
    return getattr(e, "winerror", None) == 17 or e.errno == errno.EXDEV


def _carry(picture: Path, target: Path) -> None:
    """
    a rename when Pictures is on the game's drive. Otherwise a copy, flushed to
    disk before the original goes: a laptop dying between the two can't then
    leave a delete that stuck and a copy that never got written
    """
    try:
        os.rename(picture, target)
        return
    except OSError as e:
        if not _other_drive(e):
            raise
    st = picture.stat()
    # under a name that says it isn't done, so a power cut mid copy leaves a
    # .part beside the album instead of a broken picture in it
    part = _free_name(target.parent, target.name + ".part")
    made = None
    try:
        with open(picture, "rb") as src:
            # "x", so the only file it ever takes back below is the one it made
            with open(part, "xb") as out:
                made = part
                shutil.copyfileobj(src, out, 1 << 20)
                out.flush()
                os.fsync(out.fileno())
        # the date it was taken is what sorts it in Pictures
        os.utime(part, ns=(st.st_atime_ns, st.st_mtime_ns))
        if os.path.lexists(target):
            raise FileExistsError(errno.EEXIST, "already there", str(target))
        os.rename(part, target)
        made = target
        # out here, since Windows won't delete a file that's still open. A
        # read-only shot, or Defender, can stop it once the copy's made
        os.unlink(picture)
    except BaseException:
        if made is not None:
            try:
                os.unlink(made)
            except OSError:
                pass
        raise


def _refuses(album: Path) -> bool:
    """
    whether it's the folder saying no rather than the one shot. A shot another
    program has open fails the same way, and it isn't Controlled folder access
    """
    probe = _free_name(album, "ArmyOfOne check.tmp")
    try:
        with open(probe, "x"):
            pass
    except PermissionError:
        return True
    except OSError:
        return False
    try:
        os.unlink(probe)
    except OSError:
        pass
    return False


def _to_album(pictures: list, album: Path, done: Vanilla) -> list:
    """
    the screenshots into Pictures, answering the ones that didn't make it.
    Stops at the first refusal of the folder itself: that's Controlled folder
    access keeping an unsigned app out, and trying the rest only puts up a
    Defender alert for every one
    """
    left = []
    made = [f for f in (album, album.parent) if not f.exists()]
    try:
        album.mkdir(parents=True)
    except FileExistsError:
        pass
    except OSError as e:
        done.pictures_blocked = isinstance(e, PermissionError)
        left = list(pictures)
        pictures = []
    for n, picture in enumerate(pictures):
        mode = None
        try:
            target = _free_name(album, picture.name)
            # a read-only shot would copy and then refuse the delete
            try:
                mode = picture.stat().st_mode
                os.chmod(picture, mode | stat.S_IWRITE)
            except OSError:
                pass
            _carry(picture, target)
            done.pictures.append(target)
        except OSError as e:
            if mode is not None:
                try:
                    os.chmod(picture, mode)
                except OSError:
                    pass
            left.append(picture)
            # trying the rest against a folder that says no is only more alerts
            if isinstance(e, PermissionError) and _refuses(album):
                done.pictures_blocked = True
                left += pictures[n + 1:]
                break
    # the folders made for nothing go again, ArmyOfOne's too if it was new
    for folder in made if not done.pictures else ():
        try:
            folder.rmdir()
        except OSError:
            break
    return left


def _empty_out(vault: Path) -> None:
    """a backup nothing made it into, folders and all, taken back"""
    for path in sorted((p for p in _walk(vault)), key=lambda p: len(p.parts), reverse=True):
        try:
            path.rmdir()
        except OSError:
            return
    # and ArmyOfOne backup with it, when this was going to be its first
    for folder in (vault, vault.parent):
        try:
            folder.rmdir()
        except OSError:
            return


def back_to_vanilla(install_dir: Path, manifest, state_path: Path, album: Path | None = None,
                    on_line=None, today: date | None = None,
                    album_missing: bool = False) -> Vanilla:
    """
    Revert first, then the sweep. A revert that couldn't finish stops it there:
    a file of ours still on disk would land in the backup folder looking like
    somebody else's mod, and the record still saying it's in would lie about it.

    `album` is where pictures go, the user's Pictures folder when they said
    keep them. None puts them in the backup folder with the rest, and
    `album_missing` says that's because Windows couldn't say where Pictures is.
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
    flag = _flag_off(install_dir, manifest)
    done.reverted += flag
    if not all(r.ok for r in done.reverted):
        return done
    for r in flag:
        say(f"[vanilla] the 4GB patch {r.detail}")

    done.unsure = _not_the_games_folder(install_dir, manifest)
    if done.unsure:
        return done
    for entry in leftovers(install_dir, manifest):
        _drop_if_empty(entry)
    done.swept = True
    shots = screenshots(install_dir, manifest) if album is not None or album_missing else []
    left = _to_album(shots, album, done) if album is not None and shots else list(shots)
    done.pictures_stayed = len(left)
    if done.pictures:
        done.album = album
    home = exe_dir(install_dir, manifest)
    # a shot beside Lightning's exe isn't swept on its own, so one Pictures
    # wouldn't take goes to the backup with the rest, like every other
    going = leftovers(install_dir, manifest)
    going += [p for p in left if p.parent == home and p not in going]
    if not going:
        return done

    stamp = (today or date.today()).isoformat()
    vault = _fresh(install_dir / VAULT, stamp)
    try:
        vault.mkdir(parents=True)
    except OSError as e:
        # nowhere to put anything, so it all stays, and says why once rather than per file
        done.stuck.append(f"{VAULT}: couldn't be made in the game's folder ({e.strerror or e}), "
                          "so nothing was moved")
        return done
    note = None
    try:
        # first, so a run cut off partway still says what this folder is. Its
        # own name, and "x" so it can only ever make a new file: a mod's
        # README.txt from beside Lightning's exe can be in here
        note = _free_name(vault, "ArmyOfOne README.txt")
        with open(note, "x", encoding="utf-8") as out:
            # rewritten with only what made it in at the end, so this line
            # only survives a run that got cut off
            out.write(CUT_OFF + README.format(listed="\n".join(
                f"  {p.relative_to(install_dir)}" for p in going)))
    except OSError:
        note = None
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
            _move(entry, target)
        except OSError as e:
            done.stuck.append(f"{entry.name}: {_why(e, target)}")
            continue
        done.moved.append(str(relative))
        say(f"[vanilla] moved {relative}")

    # only the ones that really made it in, a shot that got stuck is in done.stuck
    done.pictures_stayed = sum(not os.path.lexists(p) for p in left)
    if not done.moved:
        if note is not None:
            try:
                note.unlink()
            except OSError:
                pass
        _empty_out(vault)
        return done
    done.vault = vault
    if note is not None:
        # ours from a moment ago, now saying only what really went in
        try:
            note.write_text(README.format(listed="\n".join(f"  {name}" for name in done.moved)),
                            encoding="utf-8")
        except OSError:
            pass
    return done
