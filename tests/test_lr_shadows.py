"""
LR Shadows: our NovaFix add-on that gives the game's own shadows bigger maps,
an optional row that's on by default, and one that leaves the map size to
Savior's Patch when Savior's sets its own.
"""
import json
import re
import subprocess
from pathlib import Path

import pytest

from patcher.engine import RUNTIME_LOGS, PatchStatus, run_patches
from patcher.manifest import load_manifest
from patcher.novafix_config import SAVIORS_SETTINGS
from patcher.revert import revert_patch
from patcher.state import applied_recorder, record_reader

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets" / "mods" / "lr-shadows"
SOURCE = ROOT / "addon-src" / "lr-shadows" / "lr_shadows.cpp"


def lr():
    return load_manifest(ROOT / "manifests" / "ffxiii3.json")


def shadows(m):
    return next(p for p in m.patches if p.id == "install_lr_shadows")


def apply(root, m, state):
    # NovaFix counts as in already: its own install has tests of its own
    results = run_patches(root, m, {"install_lr_shadows"},
                          already_applied_check=lambda pid: pid == "install_novafix",
                          on_applied=applied_recorder(root, m, state),
                          recorded=record_reader(state))
    return next(r for r in results if r.patch_id == "install_lr_shadows")


@pytest.fixture
def game(tmp_path):
    root = tmp_path / "LIGHTNING RETURNS FINAL FANTASY XIII"
    root.mkdir()
    (root / "LRFF13.exe").write_bytes(b"MZ")
    return root


def test_it_rides_the_fabula_lous_row_which_is_on_unless_the_player_unticks_it():
    """LR's look is one row: the preset, the bigger shadow maps and the AO"""
    jobs = json.loads((ROOT / "ui" / "jobs.json").read_text(encoding="utf-8"))
    lr_jobs = {j["id"]: j for g in jobs["games"] if g["id"] == "lr" for j in g["jobs"]}
    assert "lrshadows" not in lr_jobs
    assert lr_jobs["reshade"]["kind"] == "optional" and lr_jobs["reshade"]["default"] is True

    patch = shadows(lr())
    assert patch.ui_job_id == "reshade" and patch.part_of == "install_reshade"
    assert patch.default_enabled and not patch.in_mods
    assert patch.requires == ["install_novafix"]


def test_it_goes_into_whichever_addon_folder_novafix_is_reading(game, tmp_path):
    (game / "mods").mkdir()
    result = apply(game, lr(), tmp_path / "state.json")

    assert result.status == PatchStatus.APPLIED, result.detail
    home = game / "mods" / "lr-shadows"
    for name in ("lr_shadows.asi", "lr-shadows.ini", "LICENSE-MinHook.txt"):
        assert (home / name).is_file(), name
    assert not (game / "addons").exists()


def test_revert_takes_the_addon_and_its_log_and_leaves_the_players_ini(game, tmp_path):
    m, state = lr(), tmp_path / "state.json"
    assert apply(game, m, state).status == PatchStatus.APPLIED
    home = game / "addons" / "lr-shadows"
    ini = home / "lr-shadows.ini"
    ini.write_text(ini.read_text(encoding="utf-8").replace("MapSize=2048", "MapSize=4096"))
    (home / "lr-shadows.log").write_text("ready, maps at 4096\n")

    # a second Apply doesn't put the shipped ini back over theirs
    assert apply(game, m, state).status == PatchStatus.APPLIED
    assert "MapSize=4096" in ini.read_text(encoding="utf-8")

    undone = revert_patch(game, m, shadows(m), state)

    assert undone.ok, undone.detail
    assert not (home / "lr_shadows.asi").exists()
    assert not (home / "lr-shadows.log").exists()
    assert "MapSize=4096" in ini.read_text(encoding="utf-8")


def test_the_shipped_ini_says_what_the_addon_reads():
    """an ini that drifts still loads, it just quietly does nothing when somebody edits it"""
    text = (ASSETS / "lr-shadows.ini").read_text(encoding="utf-8")
    source = SOURCE.read_text(encoding="utf-8")
    keys = {"Enabled", "MapSize"}
    for key in keys:
        assert f'L"{key}"' in source
    assert "[Shadows]" in text and 'L"Shadows"' in source
    assert set(re.findall(r"^(\w+)=", text, re.M)) == keys
    # the default it ships with is the one it falls back to without an ini
    assert "\nMapSize=2048\n" in text and 'L"MapSize", 2048' in source
    assert "\nEnabled=1\n" in text and 'L"Enabled", 1' in source


def test_it_reads_the_same_shadow_key_the_settings_drawer_writes_into_saviors():
    """a rename on either side would have both mods resizing the same maps"""
    written = {key for s in SAVIORS_SETTINGS for _, pairs in s.expand for key, _ in pairs}
    assert "ShadowMapRes" in written
    assert '"ShadowMapRes="' in SOURCE.read_text(encoding="utf-8")


def test_revert_knows_what_it_writes_beside_itself():
    assert RUNTIME_LOGS["install_lr_shadows"] == ("lr-shadows.log",)


def test_the_addon_is_32_bit_and_brings_no_d3d9_of_its_own():
    """
    NovaFix skips anything that isn't i386 without a word, and importing d3d9
    would load the system one ahead of NovaFix's
    """
    data = (ASSETS / "lr_shadows.asi").read_bytes()
    pe = int.from_bytes(data[0x3C:0x40], "little")
    assert data[:2] == b"MZ" and data[pe:pe + 4] == b"PE\0\0"
    assert int.from_bytes(data[pe + 4:pe + 6], "little") == 0x14C

    try:
        dump = subprocess.run(["i686-w64-mingw32-objdump", "-p", str(ASSETS / "lr_shadows.asi")],
                              capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("no mingw objdump to read the import table with")
    imports = {line.split(":", 1)[1].strip().lower() for line in dump.splitlines() if "DLL Name:" in line}
    assert imports <= {"kernel32.dll", "msvcrt.dll"}


def test_the_shipped_addon_is_built_from_this_source():
    """a log line only the current source has, so a stale .asi left in assets shows up here"""
    data = (ASSETS / "lr_shadows.asi").read_bytes()
    source = SOURCE.read_text(encoding="utf-8")
    for line in ("no bigger maps fit, shadows are the game's", "couldn't mark a %ux%u shadow map"):
        assert line in source and line.encode() in data, line
    # Savior's is told apart from other dinput8 loaders by naming its own ini
    assert b"SaviorsPatch.ini" in data
