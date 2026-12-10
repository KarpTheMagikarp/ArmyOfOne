"""
Back to vanilla on made up installs: ours comes off through Revert, anything
else beside the exe moves into the dated backup folder, and nothing is ever
deleted or taken from the game itself.
"""

import shutil
import struct
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from patcher import vanilla
from patcher.engine import run_patches
from patcher.manifest import load_manifest
from patcher.state import load_state, record_applied

REPO = Path(__file__).resolve().parent.parent
DAY = date(2026, 12, 10)


def fake_pe():
    header = bytearray(0x80)
    struct.pack_into("<I", header, 0x3C, 0x80)
    return bytes(header) + b"PE\x00\x00" + bytes(20) + b"pad"


def game(tmp_path, game_id="ffxiii2"):
    m = load_manifest(REPO / "manifests" / f"{game_id}.json")
    # where Steam puts every game, which the sweep holds out for
    root = tmp_path / "steamapps" / "common" / game_id
    exe = root / m.executable_relative_path
    exe.parent.mkdir(parents=True)
    exe.write_bytes(fake_pe())
    for name in vanilla.SHIPPED[game_id]:
        spot = exe.parent / name
        if name == "weiss_data":
            (spot / "sys").mkdir(parents=True)
            (spot / "sys" / "white_imga.win32.bin").write_bytes(b"the game")
        elif not spot.exists():
            spot.write_bytes(f"shipped {name}".encode())
    return m, root, exe.parent


def apply(root, m, state_path, ids):
    return run_patches(
        root, m, ids,
        on_applied=lambda r: record_applied(state_path, r.patch_id, r.installed_files,
                                            r.revert_info),
        fetch=lambda u: (_ for _ in ()).throw(OSError("offline")))


def everything(folder: Path) -> dict:
    # the undo store's lock is Revert's, made whether there was anything to undo or not
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and ".patcher-undo" not in p.parts}


def test_ours_comes_off_and_everything_else_moves_untouched(tmp_path):
    m, root, home = game(tmp_path)
    # what a modded XIII-2 had before ArmyOfOne, in the shapes real ones come in
    (home / "winmm.dll").write_bytes(b"community audio fix")
    (home / "NovaFix.log").write_bytes(b"old run")
    (home / "NovaFixCrashDumps").mkdir()
    (home / "NovaFixCrashDumps" / "crash.dmp").write_bytes(b"dump")
    (home / "ffxiii2img.exe.Backup").write_bytes(b"a tool's exe backup")
    (home / "notes.unknown").write_bytes(b"not a mod shape")
    (home / "d3d9.dll").write_bytes(b"an older NovaFix")
    state = tmp_path / "state.json"
    results = apply(root, m, state, {"install_novafix", "install_audio_fix"})
    picked = [r for r in results if r.patch_id in ("install_novafix", "install_audio_fix")]
    assert all(r.status == "applied" for r in picked), [(r.patch_id, r.detail) for r in picked]
    assert (home / "addons" / "xiii2-audio" / "xiii2_audio.asi").is_file()
    assert (home / "d3d9.dll").read_bytes() != b"an older NovaFix"
    shipped = {n: (home / n).read_bytes() for n in vanilla.SHIPPED["ffxiii2"]}
    # the older NovaFix Apply set aside comes back through Revert and then moves,
    # which is the bug this fixes: it used to be left loading
    theirs = {"winmm.dll": b"community audio fix", "NovaFix.log": b"old run",
              "d3d9.dll": b"an older NovaFix"}

    done = vanilla.back_to_vanilla(root, m, state, today=DAY)

    assert done.ok, (done.reverted, done.stuck)
    assert load_state(state)["applied_patches"] == {}
    assert not (home / "addons" / "xiii2-audio" / "xiii2_audio.asi").exists()
    vault = root / vanilla.VAULT / "2026-12-10"
    assert done.vault == vault
    where = home.relative_to(root)
    for name, body in theirs.items():
        assert not (home / name).exists()
        assert (vault / where / name).read_bytes() == body
    assert (vault / where / "NovaFixCrashDumps" / "crash.dmp").read_bytes() == b"dump"
    # the game, its exe, a copy of the exe and anything that isn't mod shaped stay
    assert {n: (home / n).read_bytes() for n in shipped} == shipped
    assert (home / "ffxiii2img.exe").read_bytes() == fake_pe()
    assert (home / "ffxiii2img.exe.Backup").is_file()
    assert (home / "notes.unknown").is_file()
    readme = (vault / "ArmyOfOne README.txt").read_text(encoding="utf-8")
    assert "winmm.dll" in readme and "move it back" in readme


def test_a_revert_that_failed_moves_nothing(tmp_path, monkeypatch):
    m, root, home = game(tmp_path)
    (home / "winmm.dll").write_bytes(b"theirs")
    import patcher.revert as revert
    monkeypatch.setattr(revert, "revert_all", lambda *a, **k: [
        SimpleNamespace(ok=False, patch_id="install_novafix", label="NovaFix",
                        detail="d3d9.dll is in use")])

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert not done.ok and not done.swept and not done.moved
    assert (home / "winmm.dll").read_bytes() == b"theirs"
    assert not (root / vanilla.VAULT).exists()


def test_pictures_go_to_the_album_and_never_collide(tmp_path):
    m, root, home = game(tmp_path)
    shots = home / "ReShade" / "Screenshots"
    shots.mkdir(parents=True)
    (shots / "shot.png").write_bytes(b"one")
    (home / "shot.png").write_bytes(b"two")
    (home / "ReShade" / "ReShade.ini").write_bytes(b"[GENERAL]")
    album = tmp_path / "Pictures" / "ArmyOfOne" / "FINAL FANTASY XIII-2"

    assert len(vanilla.screenshots(root, m)) == 2
    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=album, today=DAY)

    assert done.ok
    assert sorted(p.read_bytes() for p in album.iterdir()) == [b"one", b"two"]
    assert sorted(p.name for p in album.iterdir()) == ["shot (2).png", "shot.png"]
    # the rest of the folder still goes to the backup, minus the pictures
    moved = done.vault / home.relative_to(root) / "ReShade"
    assert (moved / "ReShade.ini").read_bytes() == b"[GENERAL]"
    assert not any(moved.rglob("*.png"))


def test_without_an_album_pictures_stay_with_the_rest(tmp_path):
    m, root, home = game(tmp_path)
    (home / "shot.png").write_bytes(b"pic")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.pictures == []
    assert (done.vault / home.relative_to(root) / "shot.png").read_bytes() == b"pic"


def test_a_second_run_the_same_day_gets_its_own_folder(tmp_path):
    m, root, home = game(tmp_path)
    (home / "d3d9.dll").write_bytes(b"first")
    first = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)
    (home / "d3d9.dll").write_bytes(b"second")
    second = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert first.vault.name == "2026-12-10" and second.vault.name == "2026-12-10 (2)"
    where = home.relative_to(root)
    assert (first.vault / where / "d3d9.dll").read_bytes() == b"first"
    assert (second.vault / where / "d3d9.dll").read_bytes() == b"second"


def test_nothing_extra_means_no_backup_folder(tmp_path):
    m, root, home = game(tmp_path)
    before = everything(root)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.ok and done.vault is None
    assert everything(root) == before
    assert not (root / vanilla.VAULT).exists()


def test_lightning_keeps_its_data_folder_and_the_undo_store(tmp_path):
    # LR's exe is in the top folder, so the backup folder, the undo store and
    # weiss_data all sit beside it and none of them is a mod
    m, root, home = game(tmp_path, "ffxiii3")
    assert home == root
    (root / ".patcher-undo").mkdir()
    (root / ".patcher-undo" / "journal").write_bytes(b"ours")
    (root / "DirectInput.ini").write_bytes(b"the game's own")
    (root / "addons" / "someones-mod").mkdir(parents=True)
    (root / "addons" / "someones-mod" / "mod.asi").write_bytes(b"theirs")
    (root / "dinput8.dll").write_bytes(b"a loader")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.ok
    assert sorted(done.moved) == ["addons", "dinput8.dll"]
    assert (root / "weiss_data" / "sys" / "white_imga.win32.bin").read_bytes() == b"the game"
    assert (root / ".patcher-undo" / "journal").read_bytes() == b"ours"
    assert (root / "DirectInput.ini").read_bytes() == b"the game's own"
    assert (done.vault / "addons" / "someones-mod" / "mod.asi").read_bytes() == b"theirs"
    # and a second run never sweeps the backup folder into itself
    (root / "d3d9.dll").write_bytes(b"later")
    again = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)
    assert again.moved == ["d3d9.dll"]


def test_a_shipped_name_in_another_case_still_stays(tmp_path):
    m, root, home = game(tmp_path)
    (home / "steam_api.dll").rename(home / "STEAM_API.DLL")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.moved == [] and (home / "STEAM_API.DLL").is_file()


def test_the_drawers_mods_beside_the_exe_come_off_through_their_own_remove(tmp_path):
    # HD Fonts and GUI's version.dll: swept instead, its record would outlive
    # its files, and the drawer would list it and refuse any other version.dll
    from patcher.mods import loader_mods
    from patcher.paths import undo_store_for

    m, root, home = game(tmp_path)
    store = undo_store_for(root)
    loader_mods.install(home, store, "HD Fonts and GUI",
                        {"version.dll": "version.dll", "a.dds": "hd_textures/a.dds"},
                        lambda name: b"MZ fonts" if name.endswith(".dll") else b"DDS")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.ok, done.reverted
    assert loader_mods.records(store) == []
    assert not (home / "version.dll").exists() and not (home / "hd_textures").exists()
    # it came off as ours, so nothing of it lands in the backup as somebody's mod
    assert done.vault is None
    assert [r.label for r in done.took_off] == ["HD Fonts and GUI"]


def test_a_drawer_mod_that_wont_come_off_stops_the_sweep(tmp_path, monkeypatch):
    from patcher.mods import loader_mods
    from patcher.paths import undo_store_for

    m, root, home = game(tmp_path)
    loader_mods.install(home, undo_store_for(root), "HD Fonts and GUI",
                        {"version.dll": "version.dll"}, lambda name: b"MZ fonts")
    (home / "winmm.dll").write_bytes(b"theirs")

    def stuck(*a):
        raise loader_mods.LoaderError("version.dll is in use")
    monkeypatch.setattr(loader_mods, "remove", stuck)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert not done.ok and not done.swept
    assert (home / "winmm.dll").read_bytes() == b"theirs"


def test_only_pictures_someone_took_count_as_screenshots(tmp_path):
    # reshade-shaders' Textures are what the effects draw with, and they stay
    # with the rest of the folder so moving it back gives a working ReShade
    m, root, home = game(tmp_path)
    textures = home / "reshade-shaders" / "Textures"
    textures.mkdir(parents=True)
    (textures / "LUT.png").write_bytes(b"lut")
    shots = home / "ReShade" / "Screenshots"
    shots.mkdir(parents=True)
    (shots / "taken.png").write_bytes(b"shot")
    (home / "ffxiii2img 2026-12-10.png").write_bytes(b"beside")
    album = tmp_path / "Pictures"

    assert sorted(p.name for p in vanilla.screenshots(root, m)) == \
        ["ffxiii2img 2026-12-10.png", "taken.png"]
    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=album, today=DAY)

    assert sorted(p.name for p in album.iterdir()) == ["ffxiii2img 2026-12-10.png", "taken.png"]
    kept = done.vault / home.relative_to(root) / "reshade-shaders" / "Textures" / "LUT.png"
    assert kept.read_bytes() == b"lut"


def test_an_hd_restore_with_nothing_to_put_back_isnt_counted_as_taken_off():
    from patcher.revert import HD_PATCH, RevertResult

    done = vanilla.Vanilla(reverted=[
        RevertResult(HD_PATCH, "HD Project", True, "nothing of its own to put back"),
        RevertResult("install_novafix", "NovaFix", True, "removed d3d9.dll", ["d3d9.dll"]),
        RevertResult(HD_PATCH, "HD Project", True, "put back", [], ["white_imga.win32.bin"])])

    assert [r.label for r in done.took_off] == ["NovaFix", "HD Project"]


def test_a_mod_dropped_again_never_matches_its_spot_in_the_backup(tmp_path):
    from patcher.mods.game_files import Game

    root = tmp_path / "game"
    (root / vanilla.VAULT / "2026-12-10" / "SomeMod").mkdir(parents=True)
    (root / vanilla.VAULT / "2026-12-10" / "SomeMod" / "config.ini").write_bytes(b"x")
    (root / "bin").mkdir()
    (root / "bin" / "game.exe").write_bytes(b"MZ")

    files, folders, programs, leaves = Game(root, [], {}, {}).disk()

    assert not any(k.startswith("armyofone backup") for k in [*files, *folders])
    assert "config.ini" not in leaves


def test_the_real_xiii_folder_comes_back_to_exactly_what_steam_ships(tmp_path):
    # Cody's XIII bin as filmed: our NovaFix, shim, Save Anywhere and ReShade
    # applied for real, plus what playing on it leaves behind
    m, root, home = game(tmp_path, "ffxiii")
    (home / "untouched.exe").write_bytes(b"an old 4GB tool's copy")
    state = tmp_path / "state.json"
    wanted = {"install_novafix", "install_dinput8_shim", "install_save_anywhere", "install_reshade"}
    results = apply(root, m, state, wanted)
    went = {r.patch_id for r in results if r.status == "applied"}
    assert {"install_novafix", "install_reshade", "install_save_anywhere"} <= went, \
        [(r.patch_id, r.status, r.detail) for r in results if r.patch_id in wanted]
    (home / "NovaFix.log").write_bytes(b"a run")
    (home / "ReShade" / "Screenshots").mkdir(parents=True)
    (home / "ReShade" / "Screenshots" / "ffxiiiimg 2026-12-10.png").write_bytes(b"shot")
    debug = home / "addons" / "xiii-save-anywhere" / "debug"
    debug.mkdir(parents=True)
    (debug / "pause-1.bin").write_bytes(b"dump")
    shipped = {p.name: p.read_bytes() for p in home.iterdir() if p.name.lower() in
               vanilla.SHIPPED["ffxiii"]}
    album = tmp_path / "Pictures"

    done = vanilla.back_to_vanilla(root, m, state, album=album, today=DAY)

    assert done.ok, (done.reverted, done.stuck)
    assert load_state(state)["applied_patches"] == {}
    left = sorted(p.name for p in home.iterdir())
    assert left == sorted([*shipped, "untouched.exe"]), left
    assert {n: (home / n).read_bytes() for n in shipped} == shipped
    assert [p.read_bytes() for p in album.iterdir()] == [b"shot"]
    # nothing of ours went to the backup as somebody's mod: only what playing made
    if done.vault:
        backed = everything(done.vault)
        assert not any(name.endswith(("d3d9.dll", "dinput8.dll", ".asi")) for name in backed), backed


def test_the_real_xiii2_folder_loses_only_its_logs(tmp_path):
    # XIII-2's bin as it is now: vanilla, an old tool's exe copies and two logs
    m, root, home = game(tmp_path, "ffxiii2")
    (home / "ffxiii2img.exe.Backup").write_bytes(b"copy")
    (home / "untouched.exe").write_bytes(b"copy")
    (home / "HDTextures.log").write_bytes(b"log")
    (home / "lr-input-probe.log").write_bytes(b"log")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.ok
    assert sorted(Path(p).name for p in done.moved) == ["HDTextures.log", "lr-input-probe.log"]
    assert (home / "ffxiii2img.exe.Backup").is_file() and (home / "untouched.exe").is_file()


def test_the_real_lr_folder_keeps_steams_own_folders(tmp_path):
    # LR's exe sits in the top folder, so whatever Steam keeps there has to stay
    m, root, home = game(tmp_path, "ffxiii3")
    (root / ".patcher-undo").mkdir()
    (root / "_CommonRedist" / "DirectX").mkdir(parents=True)
    (root / "_CommonRedist" / "DirectX" / "DXSETUP.exe").write_bytes(b"MZ")
    (root / "SomethingElse").mkdir()
    state = tmp_path / "state.json"
    results = apply(root, m, state, {"install_novafix", "install_lr_mouse", "install_reshade"})
    assert "install_novafix" in {r.patch_id for r in results if r.status == "applied"}
    (root / "NovaFixCrashDumps").mkdir()
    (root / "NovaFixCrashDumps" / "crash.dmp").write_bytes(b"dump")

    done = vanilla.back_to_vanilla(root, m, state, today=DAY)

    assert done.ok, (done.reverted, done.stuck)
    assert (root / "_CommonRedist" / "DirectX" / "DXSETUP.exe").is_file()
    assert (root / "SomethingElse").is_dir()
    assert (root / "weiss_data" / "sys" / "white_imga.win32.bin").read_bytes() == b"the game"
    assert not (root / "d3d9.dll").exists() and not (root / "addons").exists()
    assert sorted(done.moved) == ["NovaFixCrashDumps"]


def test_a_mods_own_readme_survives_the_backups_note(tmp_path):
    # Lightning's exe is in its top folder, so a mod's README.txt beside it
    # lands at the backup's top level, where the note goes
    m, root, home = game(tmp_path, "ffxiii3")
    (root / "README.txt").write_bytes(b"the mod's notes")
    (root / "d3d9.dll").write_bytes(b"a hand installed mod")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.ok and "README.txt" not in done.moved
    # docs aren't moved from a top folder at all, and the note has its own name
    assert (root / "README.txt").read_bytes() == b"the mod's notes"
    assert (done.vault / "ArmyOfOne README.txt").is_file()


def test_the_note_never_writes_over_a_file_already_in_the_backup(tmp_path):
    m, root, home = game(tmp_path)
    (home / "ArmyOfOne README.txt").write_bytes(b"theirs, somehow")
    (home / "d3d9.dll").write_bytes(b"mod")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert (done.vault / home.relative_to(root) / "ArmyOfOne README.txt").read_bytes() == \
        b"theirs, somehow"
    assert (done.vault / "ArmyOfOne README.txt").read_text(encoding="utf-8").startswith("These")


def test_a_linked_folder_moves_as_the_link_and_whats_behind_it_is_never_touched(tmp_path):
    m, root, home = game(tmp_path)
    elsewhere = tmp_path / "D" / "AllMyScreenshots"
    (elsewhere / "Witcher3").mkdir(parents=True)
    (elsewhere / "Witcher3" / "w3.png").write_bytes(b"w3")
    (elsewhere / "empty album").mkdir()
    (home / "ReShade").mkdir()
    (home / "ReShade" / "Screenshots").symlink_to(elsewhere, target_is_directory=True)

    assert vanilla.screenshots(root, m) == []
    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=tmp_path / "Pictures",
                                   today=DAY)

    assert done.ok and done.pictures == []
    assert (elsewhere / "Witcher3" / "w3.png").read_bytes() == b"w3"
    assert (elsewhere / "empty album").is_dir()
    moved = done.vault / home.relative_to(root) / "ReShade" / "Screenshots"
    assert moved.is_symlink()


def test_a_junction_counts_as_a_link_too(tmp_path, monkeypatch):
    # Windows' junctions aren't symlinks to Python, os.path.isjunction tells them
    m, root, home = game(tmp_path)
    shared = home / "reshade-shaders"
    (shared / "Cache").mkdir(parents=True)
    real = vanilla.os.path.isjunction if hasattr(vanilla.os.path, "isjunction") else None
    monkeypatch.setattr(vanilla.os.path, "isjunction",
                        lambda p: Path(p) == shared or bool(real and real(p)), raising=False)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    # moved whole as what it is, its empty Cache never cleared through it
    assert done.moved == [str(shared.relative_to(root))]
    assert (done.vault / shared.relative_to(root) / "Cache").is_dir()


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows'")
def test_a_real_junction_is_moved_and_never_walked(tmp_path):
    m, root, home = game(tmp_path)
    outside = tmp_path / "Shared"
    (outside / "Screenshots").mkdir(parents=True)
    (outside / "Screenshots" / "other game.png").write_bytes(b"not ours")
    (outside / "Empty").mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(home / "reshade-shaders"), str(outside)],
                   check=True, capture_output=True)

    assert vanilla.screenshots(root, m) == []
    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=tmp_path / "Pictures",
                                   today=DAY)

    assert done.ok and done.pictures == []
    assert (outside / "Screenshots" / "other game.png").read_bytes() == b"not ours"
    assert (outside / "Empty").is_dir()


def test_a_game_without_its_data_folder_beside_it_isnt_swept(tmp_path):
    # LR's files copied into a shared folder or a drive by hand: no weiss_data
    # means it isn't the game's own folder, so Revert runs and nothing moves
    m, root, home = game(tmp_path, "ffxiii3")
    shutil.rmtree(root / "weiss_data")
    (root / "d3d9.dll").write_bytes(b"maybe a mod, maybe not")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert not done.swept and done.unsure and done.moved == []
    assert (root / "d3d9.dll").is_file()


def test_lrs_top_folder_only_gives_up_files_that_load_or_set_up_a_mod(tmp_path):
    m, root, home = game(tmp_path, "ffxiii3")
    for name in ("taxes 2025.txt", "wallpaper.jpg", "notes.md", "desktop.ini"):
        (root / name).write_bytes(b"the player's")
    (root / "Screenshots").mkdir()
    (root / "dxgi.dll").write_bytes(b"a mod")
    (root / "dxgi.ini").write_bytes(b"its settings")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert sorted(done.moved) == ["dxgi.dll", "dxgi.ini"]
    for name in ("taxes 2025.txt", "wallpaper.jpg", "notes.md", "desktop.ini", "Screenshots"):
        assert (root / name).exists(), name


def test_a_mods_empty_subfolders_go_with_it(tmp_path):
    m, root, home = game(tmp_path)
    (home / "SpecialK" / "Profiles" / "FFXIII-2").mkdir(parents=True)
    (home / "SpecialK" / "Logs").mkdir()
    (home / "SpecialK" / "SpecialK.ini").write_bytes(b"settings")
    (home / "addons" / "empty").mkdir(parents=True)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    kept = done.vault / home.relative_to(root) / "SpecialK"
    assert (kept / "Profiles" / "FFXIII-2").is_dir() and (kept / "Logs").is_dir()
    # our emptied add-ons folder is the one thing cleared rather than moved
    assert not (home / "addons").exists()
    assert not (done.vault / home.relative_to(root) / "addons").exists()


def test_a_copy_outside_steams_own_folders_only_gets_reverted(tmp_path):
    # LR copied by hand into a shared Games folder: everything else in there
    # belongs to other programs, so nothing beside it moves
    m, root, home = game(tmp_path, "ffxiii3")
    shared = tmp_path / "Games"
    shutil.move(str(root), str(shared))
    (shared / "plugins").mkdir()
    (shared / "plugins" / "other.dll").write_bytes(b"another program's")
    (shared / "vcruntime140.dll").write_bytes(b"another program's")

    done = vanilla.back_to_vanilla(shared, m, tmp_path / "state.json", today=DAY)

    assert not done.swept and "Steam folder" in done.unsure
    assert (shared / "plugins" / "other.dll").is_file() and (shared / "vcruntime140.dll").is_file()
