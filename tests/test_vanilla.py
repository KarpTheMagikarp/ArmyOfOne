"""
Back to vanilla on made up installs: ours comes off through Revert, anything
else beside the exe moves into the dated backup folder, and nothing is ever
deleted or taken from the game itself.
"""

import struct
from datetime import date
from pathlib import Path
from types import SimpleNamespace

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
    root = tmp_path / game_id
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
    readme = (vault / "README.txt").read_text(encoding="utf-8")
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
