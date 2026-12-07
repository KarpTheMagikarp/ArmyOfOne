"""
LR Ambient Occlusion: our NovaFix add-on that shades contact and creases inside
the game's own lighting, an optional row that's on by default, and one that
stands down when Savior's Patch has its own AO on.
"""
import json
import re
import subprocess
from pathlib import Path

import pytest

from patcher.engine import RUNTIME_LOGS, PatchStatus, run_patches
from patcher.manifest import load_manifest
from patcher.revert import revert_patch
from patcher.state import applied_recorder, record_reader

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets" / "mods" / "lr-ao"
SOURCE = ROOT / "addon-src" / "lr-ao" / "lr_ao.cpp"
SHADER = ROOT / "addon-src" / "lr-ao" / "lr_ao.hlsl"


def lr():
    return load_manifest(ROOT / "manifests" / "ffxiii3.json")


def ao(m):
    return next(p for p in m.patches if p.id == "install_lr_ao")


def apply(root, m, state):
    # NovaFix counts as in already: its own install has tests of its own
    results = run_patches(root, m, {"install_lr_ao"},
                          already_applied_check=lambda pid: pid == "install_novafix",
                          on_applied=applied_recorder(root, m, state),
                          recorded=record_reader(state))
    return next(r for r in results if r.patch_id == "install_lr_ao")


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
    assert "lrao" not in lr_jobs
    assert lr_jobs["reshade"]["kind"] == "optional" and lr_jobs["reshade"]["default"] is True

    patch = ao(lr())
    assert patch.ui_job_id == "reshade" and patch.part_of == "install_reshade"
    assert patch.default_enabled and not patch.in_mods
    assert patch.requires == ["install_novafix"]


def test_it_goes_into_whichever_addon_folder_novafix_is_reading(game, tmp_path):
    (game / "mods").mkdir()
    result = apply(game, lr(), tmp_path / "state.json")

    assert result.status == PatchStatus.APPLIED, result.detail
    home = game / "mods" / "lr-ao"
    for name in ("lr_ao.asi", "lr-ao.ini", "LICENSE-MinHook.txt"):
        assert (home / name).is_file(), name
    assert not (game / "addons").exists()


def test_revert_takes_the_addon_and_its_log_and_leaves_the_players_ini(game, tmp_path):
    m, state = lr(), tmp_path / "state.json"
    assert apply(game, m, state).status == PatchStatus.APPLIED
    home = game / "addons" / "lr-ao"
    ini = home / "lr-ao.ini"
    ini.write_text(ini.read_text(encoding="utf-8").replace("Strength=3.0", "Strength=2.0"))
    (home / "lr-ao.log").write_text("shaders: ready\n")

    # a second Apply doesn't put the shipped ini back over theirs
    assert apply(game, m, state).status == PatchStatus.APPLIED
    assert "Strength=2.0" in ini.read_text(encoding="utf-8")

    undone = revert_patch(game, m, ao(m), state)

    assert undone.ok, undone.detail
    assert not (home / "lr_ao.asi").exists()
    assert not (home / "lr-ao.log").exists()
    assert "Strength=2.0" in ini.read_text(encoding="utf-8")


def test_the_shipped_ini_says_what_the_addon_reads_and_matches_its_defaults():
    """
    an ini that drifts still loads, it just quietly does nothing when somebody
    edits it. And with no ini at all the add-on runs on its own defaults, so those
    have to be the look that was signed off, not an older one
    """
    text = (ASSETS / "lr-ao.ini").read_text(encoding="utf-8")
    source = SOURCE.read_text(encoding="utf-8")
    shipped = dict(re.findall(r"^(\w+)=(.*)$", text, re.M))
    assert "[AO]" in text and 'L"AO"' in source
    for key in shipped:
        assert f'L"{key}"' in source, key
    defaults = {"Strength": "strength = 3.0f", "Radius": "radius = 0.75f", "AngleBias": "angle = 0.62f",
                "LitProtect": "litProtect = 0.85f", "LitStart": "litStart = 0.12f", "LitEnd": "litEnd = 0.45f",
                "NearStart": "nearStart = 3.0f", "NearEnd": "nearEnd = 16.0f", "Fov": "fov = 0.45f",
                "FadeStart": "fadeStart = 30.0f", "FadeEnd": "fadeEnd = 90.0f", "Sky": "sky = 1500.0f"}
    for key, line in defaults.items():
        assert float(shipped[key]) == float(line.split("= ")[1].rstrip("f")), key
        assert line in source, line
    assert shipped["Enabled"] == "1"
    # no in-game keys: a stray press shouldn't switch half the look off mid play
    for gone in ("ToggleKey", "Debug"):
        assert gone not in shipped and f'L"{gone}"' not in source, gone


def test_none_of_the_tuning_tools_ship():
    """the stencil readout and the dump.now frame dumps were for tuning, not for players"""
    source = SOURCE.read_text(encoding="utf-8")
    for gone in ("dump.now", "SkipStencil", "readStencil", "g_flat", "DumpColour"):
        assert gone not in source, gone
    assert "Flat" not in SHADER.read_text(encoding="utf-8")


def test_it_reads_the_same_ao_key_savior_writes():
    """a rename on either side would have both mods darkening the same creases"""
    assert '"AoEnable"' in SOURCE.read_text(encoding="utf-8")


def test_revert_knows_what_it_writes_beside_itself():
    assert RUNTIME_LOGS["install_lr_ao"] == ("lr-ao.log",)


def test_the_addon_is_32_bit_and_brings_no_d3d9_of_its_own():
    """
    NovaFix skips anything that isn't i386 without a word, and importing d3d9
    would load the system one ahead of NovaFix's
    """
    data = (ASSETS / "lr_ao.asi").read_bytes()
    pe = int.from_bytes(data[0x3C:0x40], "little")
    assert data[:2] == b"MZ" and data[pe:pe + 4] == b"PE\0\0"
    assert int.from_bytes(data[pe + 4:pe + 6], "little") == 0x14C

    try:
        dump = subprocess.run(["i686-w64-mingw32-objdump", "-p", str(ASSETS / "lr_ao.asi")],
                              capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("no mingw objdump to read the import table with")
    imports = {line.split(":", 1)[1].strip().lower() for line in dump.splitlines() if "DLL Name:" in line}
    # no key reading means no user32; d3dcompiler is loaded by name at startup, never imported
    assert imports <= {"kernel32.dll", "msvcrt.dll"}


def test_the_shipped_addon_is_built_from_this_source():
    """the shader rides inside the .asi as source, so a stale build shows up as a stale shader"""
    data = (ASSETS / "lr_ao.asi").read_bytes()
    assert SHADER.read_text(encoding="utf-8").encode() in data
    assert b"SaviorsPatch.ini" in data
