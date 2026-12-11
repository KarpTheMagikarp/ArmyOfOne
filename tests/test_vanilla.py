"""
Back to vanilla on made up installs: ours comes off through Revert, anything
else beside the exe moves into the dated backup folder, and nothing is ever
deleted or taken from the game itself.
"""

import os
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


def test_a_reshade_add_on_beside_the_exe_goes_too(tmp_path):
    """
    a hand-installed ReShade add-on (ShaderToggler for hiding the HUD, say) is a
    dll by another name. It was left beside LR's exe while its .ini moved
    """
    m, root, home = game(tmp_path, "ffxiii3")
    for name in ("ShaderToggler.addon", "ShaderToggler.ini", "Other.addon32", "Big.addon64"):
        (root / name).write_bytes(b"an add-on")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert sorted(done.moved) == ["Big.addon64", "Other.addon32", "ShaderToggler.addon",
                                  "ShaderToggler.ini"]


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


def test_a_screenshot_that_only_half_moves_leaves_one_copy_not_two(tmp_path, monkeypatch):
    # Pictures on another drive is a copy then a delete, and a read-only shot
    # or Defender can stop the delete once the copy's made
    m, root, home = game(tmp_path)
    shots = home / "ReShade" / "Screenshots"
    shots.mkdir(parents=True)
    (shots / "shot.png").write_bytes(b"shot")
    album = tmp_path / "Pictures"
    real_rename, real_unlink = vanilla.os.rename, vanilla.os.unlink

    def across_drives(src, dst, *a, **k):
        if Path(dst).parent == album:
            raise OSError(18, "Invalid cross-device link")
        return real_rename(src, dst, *a, **k)

    def held(path, *a, **k):
        if Path(path).name == "shot.png" and Path(path).parent == shots:
            raise PermissionError(13, "Access is denied")
        return real_unlink(path, *a, **k)
    monkeypatch.setattr(vanilla.os, "rename", across_drives)
    monkeypatch.setattr(vanilla.os, "unlink", held)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=album, today=DAY)

    assert done.pictures == [] and done.pictures_stayed == 1
    # a copy was made, so it's this shot, not Windows refusing the folder
    assert not done.pictures_blocked
    # and the folder it made for nothing goes too
    assert not album.exists()
    moved = done.vault / home.relative_to(root) / "ReShade" / "Screenshots" / "shot.png"
    assert moved.read_bytes() == b"shot"


WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="what a real Windows drive does")


@WINDOWS
def test_screenshots_cross_to_a_pictures_on_another_drive(tmp_path):
    # CI's tmp is on D: and Windows' own temp on C:, like a game on D: and
    # Pictures on C:, the usual laptop with a second drive
    import tempfile

    other = Path(tempfile.mkdtemp())
    if other.drive.lower() == tmp_path.drive.lower():
        shutil.rmtree(other, ignore_errors=True)
        pytest.skip("only one drive here")
    try:
        m, root, home = game(tmp_path)
        (home / "ReShade" / "Screenshots").mkdir(parents=True)
        (home / "ReShade" / "Screenshots" / "shot.png").write_bytes(b"across")
        album = other / "Pictures" / "ArmyOfOne" / "Final Fantasy XIII-2"

        done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=album, today=DAY)

        assert done.ok and [p.read_bytes() for p in done.pictures] == [b"across"]
        assert not (home / "ReShade").exists()
    finally:
        shutil.rmtree(other, ignore_errors=True)


@WINDOWS
def test_read_only_files_move_and_a_read_only_shot_is_never_doubled(tmp_path):
    import stat
    import tempfile

    m, root, home = game(tmp_path)
    (home / "d3d9.dll").write_bytes(b"read-only mod")
    os.chmod(home / "d3d9.dll", stat.S_IREAD)
    (home / "ReShade" / "Screenshots").mkdir(parents=True)
    shot = home / "ReShade" / "Screenshots" / "shot.png"
    shot.write_bytes(b"read-only shot")
    os.chmod(shot, stat.S_IREAD)
    other = Path(tempfile.mkdtemp())
    try:
        done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json",
                                       album=other / "Pictures", today=DAY)

        where = done.vault / home.relative_to(root)
        assert (where / "d3d9.dll").read_bytes() == b"read-only mod"
        # in Pictures or in the backup, never both and never neither
        album = list((other / "Pictures").glob("*.png")) if (other / "Pictures").is_dir() else []
        backed = list((where / "ReShade" / "Screenshots").glob("*.png")) \
            if (where / "ReShade" / "Screenshots").is_dir() else []
        assert len(album) + len(backed) == 1, (album, backed)
        assert (album or backed)[0].read_bytes() == b"read-only shot"
    finally:
        for p in [*tmp_path.rglob("*"), *other.rglob("*")]:
            try:
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass
        shutil.rmtree(other, ignore_errors=True)


@WINDOWS
def test_a_move_that_runs_past_max_path_never_loses_anything(tmp_path):
    # the backup adds ArmyOfOne backup\\<date> to every path, and a mod folder
    # already deep enough can end up past 260 characters once moved
    m, root, home = game(tmp_path)
    deep = home / "reshade-shaders"
    folder = deep
    while len(str(folder)) < 230:
        folder = folder / "effects"
    folder.mkdir(parents=True)
    (folder / "deep.fx").write_bytes(b"deep")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    # refused, and still all where it was, since a file moved past the limit
    # is one the player couldn't get back out of the backup in Explorer
    assert done.stuck and "too long" in done.stuck[0]
    assert (folder / "deep.fx").read_bytes() == b"deep"


@WINDOWS
def test_a_library_with_odd_case_and_non_ascii_names(tmp_path):
    # older Steam spells it SteamApps, and user names and library folders can
    # be anything
    base = tmp_path / "Jürgen ゲーム" / "SteamApps" / "Common"
    m = load_manifest(REPO / "manifests" / "ffxiii2.json")
    root = base / "FINAL FANTASY XIII-2"
    home = (root / m.executable_relative_path).parent
    home.mkdir(parents=True)
    (root / m.executable_relative_path).write_bytes(fake_pe())
    (home / "winmm.dll").write_bytes(b"audio fix")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.ok and done.swept
    assert (done.vault / home.relative_to(root) / "winmm.dll").read_bytes() == b"audio fix"


def test_the_reasons_a_move_fails_are_ones_a_player_can_act_on():
    target = Path("x")

    def win(code):
        e = OSError(0, "windows")
        e.winerror = code
        return e
    assert "different drive" in vanilla._why(win(17), target)
    assert "different drive" in vanilla._why(OSError(18, "Invalid cross-device link"), target)
    for e in (win(32), win(5), PermissionError(13, "Access is denied")):
        assert "using it" in vanilla._why(e, target)
    for e in (win(206), win(3), OSError(36, "too long")):
        assert "too long" in vanilla._why(e, target)


def test_a_folder_whose_files_would_end_up_past_the_limit_stays_put(tmp_path, monkeypatch):
    # the folder's own new path fits, but a file inside it wouldn't, and
    # Explorer can't open or copy a file past 260 characters
    m, root, home = game(tmp_path)
    deep = home / "reshade-shaders" / "Shaders" / "a-long-way-down"
    deep.mkdir(parents=True)
    (deep / "effect.fx").write_bytes(b"deep")
    (home / "d3d9.dll").write_bytes(b"shallow")
    vault = root / vanilla.VAULT / DAY.isoformat()
    monkeypatch.setattr(vanilla, "LONGEST",
                        len(str(vault / (deep / "effect.fx").relative_to(root))))

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.stuck == ["reshade-shaders: the path would be too long for Windows, so it was "
                          "left where it is"]
    assert (deep / "effect.fx").read_bytes() == b"deep"
    assert (done.vault / home.relative_to(root) / "d3d9.dll").read_bytes() == b"shallow"


def test_windows_refusing_pictures_stops_at_the_first_shot(tmp_path, monkeypatch):
    # Controlled folder access refuses an unsigned app, with a Defender alert
    # each time it tries
    m, root, home = game(tmp_path)
    shots = home / "ReShade" / "Screenshots"
    shots.mkdir(parents=True)
    for name in ("a.png", "b.png", "c.png"):
        (shots / name).write_bytes(name.encode())
    album = tmp_path / "Pictures" / "ArmyOfOne" / "FINAL FANTASY XIII-2"
    tries, real_rename, real_open = [], os.rename, open

    def protected(path):
        return album in Path(path).parents

    def rename(src, dst, *a, **k):
        if protected(dst):
            tries.append(src)
            raise PermissionError(13, "Access is denied", str(dst))
        return real_rename(src, dst, *a, **k)

    def opener(path, *a, **k):
        if protected(path):
            raise PermissionError(13, "Access is denied", str(path))
        return real_open(path, *a, **k)
    monkeypatch.setattr(vanilla.os, "rename", rename)
    monkeypatch.setattr(vanilla, "open", opener, raising=False)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=album, today=DAY)

    assert len(tries) == 1
    assert done.pictures_blocked and done.pictures_stayed == 3 and done.album is None
    assert not album.exists()
    kept = done.vault / home.relative_to(root) / "ReShade" / "Screenshots"
    assert sorted(p.read_bytes() for p in kept.iterdir()) == [b"a.png", b"b.png", b"c.png"]


def test_a_shot_another_program_has_open_isnt_blamed_on_windows_security(tmp_path, monkeypatch):
    m, root, home = game(tmp_path)
    shots = home / "ReShade" / "Screenshots"
    shots.mkdir(parents=True)
    for name in ("a.png", "b.png", "c.png"):
        (shots / name).write_bytes(name.encode())
    album = tmp_path / "Pictures"
    real = vanilla._carry

    def carry(picture, target):
        if picture.name == "a.png":
            raise PermissionError(32, "being used by another process")
        return real(picture, target)
    monkeypatch.setattr(vanilla, "_carry", carry)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=album, today=DAY)

    assert not done.pictures_blocked and done.pictures_stayed == 1
    assert sorted(p.name for p in album.iterdir()) == ["b.png", "c.png"]
    kept = done.vault / home.relative_to(root) / "ReShade" / "Screenshots"
    assert [p.name for p in kept.iterdir()] == ["a.png"]


def across(monkeypatch, shot):
    """Pictures on another drive, for the shot's own rename and nothing else"""
    real = os.rename

    def rename(src, dst, *a, **k):
        if Path(src) == shot:
            raise OSError(18, "cross-device")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(vanilla.os, "rename", rename)


def test_a_copy_to_another_drive_is_on_disk_before_the_shot_goes(tmp_path, monkeypatch):
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"x" * 3000)
    os.utime(shot, (1_700_000_000, 1_700_000_000))
    target = tmp_path / "Pictures" / "shot.png"
    target.parent.mkdir()
    real_fsync, real_unlink, order = os.fsync, os.unlink, []
    across(monkeypatch, shot)
    monkeypatch.setattr(vanilla.os, "fsync", lambda fd: (order.append("fsync"), real_fsync(fd)))
    monkeypatch.setattr(vanilla.os, "unlink",
                        lambda p, *a, **k: (order.append("unlink"), real_unlink(p, *a, **k)))

    vanilla._carry(shot, target)

    assert order[:2] == ["fsync", "unlink"] and not shot.exists()
    assert target.read_bytes() == b"x" * 3000
    assert sorted(p.name for p in target.parent.iterdir()) == ["shot.png"]
    assert int(target.stat().st_mtime) == 1_700_000_000


def test_a_copy_never_takes_back_a_file_it_didnt_make(tmp_path, monkeypatch):
    # the name was free a moment ago, and something put a file there since
    shot, target = tmp_path / "shot.png", tmp_path / "taken.png"
    shot.write_bytes(b"mine")
    target.write_bytes(b"someone else's")
    across(monkeypatch, shot)

    with pytest.raises(FileExistsError):
        vanilla._carry(shot, target)
    assert target.read_bytes() == b"someone else's" and shot.read_bytes() == b"mine"
    # and its own half took itself back
    assert sorted(p.name for p in tmp_path.iterdir()) == ["shot.png", "taken.png"]


def test_a_copy_cut_off_by_a_power_cut_is_never_a_broken_picture(tmp_path, monkeypatch):
    # no except runs when the power goes, so stand in for that with an fsync
    # that never comes back and a clean-up that never happens
    shot, target = tmp_path / "shot.png", tmp_path / "Pictures" / "shot.png"
    shot.write_bytes(b"mine")
    target.parent.mkdir()
    across(monkeypatch, shot)

    class PowerCut(BaseException):
        pass

    def fsync(fd):
        raise PowerCut
    monkeypatch.setattr(vanilla.os, "fsync", fsync)
    monkeypatch.setattr(vanilla.os, "unlink", lambda *a, **k: None)

    with pytest.raises(PowerCut):
        vanilla._carry(shot, target)
    assert [p.name for p in target.parent.iterdir()] == ["shot.png.part"]
    assert shot.read_bytes() == b"mine"


def test_a_width_windows_counts_twice_is_counted_twice():
    # an emoji or a rare CJK character is one code point but two UTF-16 units
    assert vanilla._wlen("C:/games/a") == 10
    assert vanilla._wlen("C:/games/\U0001F3AE") == 11


def test_a_backup_folder_that_cant_be_made_moves_nothing_and_says_so_once(tmp_path, monkeypatch):
    m, root, home = game(tmp_path)
    (home / "d3d9.dll").write_bytes(b"mod")
    (home / "winmm.dll").write_bytes(b"mod")
    real = Path.mkdir

    def mkdir(self, *a, **k):
        if vanilla.VAULT in self.parts:
            raise PermissionError(13, "Access is denied")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "mkdir", mkdir)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert len(done.stuck) == 1 and "nothing was moved" in done.stuck[0]
    assert done.moved == [] and (home / "d3d9.dll").exists() and (home / "winmm.dll").exists()


def test_a_pictures_folder_that_cant_be_made_is_the_same_refusal(tmp_path, monkeypatch):
    m, root, home = game(tmp_path)
    (home / "shot.png").write_bytes(b"pic")
    album = tmp_path / "Pictures" / "ArmyOfOne"
    real = Path.mkdir

    def mkdir(self, *a, **k):
        if self == album:
            raise PermissionError(13, "Access is denied", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "mkdir", mkdir)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=album, today=DAY)

    assert done.pictures_blocked and done.pictures_stayed == 1
    assert (done.vault / home.relative_to(root) / "shot.png").read_bytes() == b"pic"


def test_no_pictures_folder_from_windows_is_never_guessed_at(monkeypatch):
    # with OneDrive backing Pictures up, ~\Pictures can be a folder the
    # player's own Pictures doesn't even show
    import patcher.download_watch as dw

    m = load_manifest(REPO / "manifests" / "ffxiii3.json")
    monkeypatch.setattr(dw, "known_folder", lambda *a, **k: None)
    monkeypatch.setattr(vanilla.sys, "platform", "win32")
    assert vanilla.album_for(m) is None

    monkeypatch.setattr(dw, "known_folder",
                        lambda *a, **k: Path("C:/Users/cody/OneDrive/Pictures"))
    album = vanilla.album_for(m)
    assert album.parent == Path("C:/Users/cody/OneDrive/Pictures/ArmyOfOne")
    assert ":" not in album.name


def test_screenshots_with_nowhere_to_go_are_counted_as_kept_in_the_backup(tmp_path):
    m, root, home = game(tmp_path)
    (home / "shot.png").write_bytes(b"pic")

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY,
                                   album_missing=True)

    assert done.pictures_stayed == 1 and not done.pictures_blocked
    assert (done.vault / home.relative_to(root) / "shot.png").read_bytes() == b"pic"


def test_lightnings_screenshots_beside_its_exe_are_picked_out_by_name(tmp_path):
    m, root, home = game(tmp_path, "ffxiii3")
    (home / "LRFF13 2026-12-10 21-04-33.png").write_bytes(b"reshade's")
    (home / "cover.png").write_bytes(b"somebody's")
    album = tmp_path / "Pictures"

    assert [p.name for p in vanilla.screenshots(root, m)] == ["LRFF13 2026-12-10 21-04-33.png"]
    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", album=album, today=DAY)

    assert [p.read_bytes() for p in album.iterdir()] == [b"reshade's"]
    # a picture that isn't a screenshot isn't a mod either, so it stays
    assert (home / "cover.png").read_bytes() == b"somebody's"


def test_a_lightning_screenshot_pictures_wont_take_goes_to_the_backup(tmp_path, monkeypatch):
    m, root, home = game(tmp_path, "ffxiii3")
    (home / "LRFF13 2026-12-10 21-04-33.png").write_bytes(b"reshade's")
    monkeypatch.setattr(vanilla, "_carry",
                        lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "denied")))

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json",
                                   album=tmp_path / "Pictures", today=DAY)

    assert done.pictures_stayed == 1 and not done.pictures_blocked
    assert (done.vault / "LRFF13 2026-12-10 21-04-33.png").read_bytes() == b"reshade's"


def test_the_backups_note_is_there_before_anything_moves_in(tmp_path, monkeypatch):
    # so a run cut off partway still leaves a folder that says what it is
    m, root, home = game(tmp_path)
    (home / "d3d9.dll").write_bytes(b"mod")
    real, seen = vanilla._move, []

    def move(entry, target):
        seen.append(sorted(p.name for p in (root / vanilla.VAULT / DAY.isoformat()).iterdir()))
        return real(entry, target)
    monkeypatch.setattr(vanilla, "_move", move)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert seen and "ArmyOfOne README.txt" in seen[0]
    note = (done.vault / "ArmyOfOne README.txt").read_text(encoding="utf-8")
    assert str(Path(done.moved[0])) in note


def test_a_backup_nothing_made_it_into_is_taken_back(tmp_path, monkeypatch):
    m, root, home = game(tmp_path)
    (home / "d3d9.dll").write_bytes(b"held open")
    (home / "mods" / "deep").mkdir(parents=True)
    (home / "mods" / "deep" / "x.ini").write_bytes(b"held too")

    def held(entry, target):
        raise PermissionError(13, "Access is denied")
    monkeypatch.setattr(vanilla, "_move", held)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert done.vault is None and len(done.stuck) == 2
    assert not (root / vanilla.VAULT).exists()
    assert (home / "d3d9.dll").read_bytes() == b"held open"


def test_armyofone_unzipped_beside_the_exe_never_moves_itself(tmp_path, monkeypatch):
    m, root, home = game(tmp_path)
    ours = home / "tools" / "ArmyOfOne"
    ours.mkdir(parents=True)
    (ours / "ArmyOfOne.exe").write_bytes(b"MZ")
    (home / "Its Own Folder").mkdir()
    (home / "Its Own Folder" / "ArmyOfOne.exe").write_bytes(b"MZ")
    (home / "d3d9.dll").write_bytes(b"mod")
    monkeypatch.setattr(vanilla.sys, "frozen", True, raising=False)

    loose = home / "ArmyOfOne.exe"
    loose.write_bytes(b"MZ")
    for name in ("_internal", "runs"):
        (home / name).mkdir()
    for name in ("portable.txt", "nexus_config.json", "patcher.log"):
        (home / name).write_bytes(b"ours")
    (home / "winmm.dll").write_bytes(b"theirs")

    for exe in (ours / "ArmyOfOne.exe", home / "Its Own Folder" / "ArmyOfOne.exe", loose):
        monkeypatch.setattr(vanilla.sys, "executable", str(exe))
        names = [p.name for p in vanilla.leftovers(root, m)]
        assert "d3d9.dll" in names
        # the folder it's in, or one that holds that folder
        assert exe.relative_to(home).parts[0] not in names
    # and unzipped loose beside the game's exe, its own files and nothing else
    # Windows sorts paths without case
    assert sorted(names, key=str.lower) == ["d3d9.dll", "Its Own Folder", "tools", "winmm.dll"]


def pe32(image_size=0, text_size=0):
    header = bytearray(0x400)
    struct.pack_into("<I", header, 0x3C, 0x80)
    header[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<HHI", header, 0x84, 0x014C, 1, 0x1234)
    struct.pack_into("<H", header, 0x84 + 16, 0xE0)
    struct.pack_into("<H", header, 0x98, 0x10B)
    struct.pack_into("<I", header, 0x98 + 56, image_size)
    text = 0x98 + 0xE0
    header[text:text + 5] = b".text"
    struct.pack_into("<I", header, text + 8, text_size)
    return bytes(header)


def recorded_apply(root, m, state, ids, monkeypatch):
    import patcher.paths
    from patcher.state import applied_recorder, record_reader, scan_patch_status

    monkeypatch.setattr(patcher.paths, "state_path_for", lambda g: state)
    status = scan_patch_status(root, m, state)
    return run_patches(root, m, ids, already_applied_check=lambda p: status.get(p, False),
                       on_applied=applied_recorder(root, m, state), recorded=record_reader(state))


@pytest.mark.parametrize("game_id", ["ffxiii2", "ffxiii3"])
def test_a_4gb_flag_from_before_us_comes_off_too(tmp_path, monkeypatch, game_id):
    from patcher.patch_ops import flip_laa_flag

    m, root, home = game(tmp_path, game_id)
    exe = root / m.executable_relative_path
    steam = pe32()
    exe.write_bytes(flip_laa_flag(steam))
    state = tmp_path / "state.json"
    # Apply sees it already on and records nothing, which is the whole problem
    recorded_apply(root, m, state, {"flip_laa_flag"}, monkeypatch)
    assert "flip_laa_flag" not in load_state(state)["applied_patches"]

    done = vanilla.back_to_vanilla(root, m, state, today=DAY)

    assert exe.read_bytes() == steam
    assert [r.patch_id for r in done.took_off] == ["flip_laa_flag"]


def test_xiii_with_a_hand_set_flag_comes_back_as_steams_exe(tmp_path, monkeypatch):
    from patcher.engine import current_cover
    from patcher.patch_ops import flip_laa_flag

    m, root, home = game(tmp_path, "ffxiii")
    exe = root / m.executable_relative_path
    steam = pe32(38899712, 13181582)
    (home / "untouched.exe").write_bytes(steam)
    exe.write_bytes(flip_laa_flag(steam))
    state = tmp_path / "state.json"
    recorded_apply(root, m, state, {"install_dinput8_shim", "flip_laa_flag"}, monkeypatch)

    vanilla.back_to_vanilla(root, m, state, today=DAY)

    # shim gone and flag left on is "Application load error 3:0000065432"
    assert current_cover(root, m) == "none"
    assert exe.read_bytes() == steam


def test_xiiis_community_exe_keeps_its_flag(tmp_path):
    from patcher.patch_ops import flip_laa_flag

    m, root, home = game(tmp_path, "ffxiii")
    exe = root / m.executable_relative_path
    community = flip_laa_flag(pe32(38313984, 13185024))
    exe.write_bytes(community)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert exe.read_bytes() == community
    assert not done.took_off


def test_an_exe_without_the_flag_isnt_rewritten(tmp_path):
    m, root, home = game(tmp_path, "ffxiii3")
    exe = root / m.executable_relative_path
    exe.write_bytes(pe32())
    os.utime(exe, (1_000_000, 1_000_000))

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert exe.stat().st_mtime == 1_000_000
    assert not done.took_off


def test_a_locked_exe_stops_before_the_sweep(tmp_path, monkeypatch):
    import patcher.engine
    from patcher.patch_ops import flip_laa_flag

    m, root, home = game(tmp_path, "ffxiii3")
    exe = root / m.executable_relative_path
    flagged = flip_laa_flag(pe32())
    exe.write_bytes(flagged)
    (home / "d3d9.dll").write_bytes(b"theirs")

    def locked(target, data):
        raise PermissionError(13, "Access is denied")
    monkeypatch.setattr(patcher.engine, "write_atomic", locked)

    done = vanilla.back_to_vanilla(root, m, tmp_path / "state.json", today=DAY)

    assert not done.ok and not done.swept
    assert [r.patch_id for r in done.reverted if not r.ok] == ["flip_laa_flag"]
    assert exe.read_bytes() == flagged
    assert (home / "d3d9.dll").read_bytes() == b"theirs"
