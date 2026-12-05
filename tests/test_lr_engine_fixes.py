"""
LR Engine Fixes: our own NovaFix add-on for the stutter, a required row, and
one that steps aside for Savior's Patch wherever the two would do the same job.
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
ASSETS = ROOT / "assets" / "mods" / "lr-engine-fixes"
SOURCE = ROOT / "addon-src" / "lr-engine-fixes" / "lr_engine_fixes.cpp"


def lr():
    return load_manifest(ROOT / "manifests" / "ffxiii3.json")


def fixes(m):
    return next(p for p in m.patches if p.id == "install_lr_engine_fixes")


def apply(root, m, state):
    # NovaFix counts as in already: its own install has tests of its own
    results = run_patches(root, m, {"install_lr_engine_fixes"},
                          already_applied_check=lambda pid: pid == "install_novafix",
                          on_applied=applied_recorder(root, m, state),
                          recorded=record_reader(state))
    return next(r for r in results if r.patch_id == "install_lr_engine_fixes")


@pytest.fixture
def game(tmp_path):
    root = tmp_path / "LIGHTNING RETURNS FINAL FANTASY XIII"
    root.mkdir()
    (root / "LRFF13.exe").write_bytes(b"MZ")
    return root


def test_it_is_a_patch_to_be_applied_not_an_extra():
    jobs = json.loads((ROOT / "ui" / "jobs.json").read_text(encoding="utf-8"))
    job = next(j for g in jobs["games"] if g["id"] == "lr" for j in g["jobs"] if j["id"] == "lrengine")
    assert job["name"] == "LR Engine Fixes"
    assert job["kind"] == "required"

    patch = fixes(lr())
    assert patch.label == "LR Engine Fixes"
    assert patch.default_enabled
    assert patch.requires == ["install_novafix"]


def test_it_goes_into_whichever_addon_folder_novafix_is_reading(game, tmp_path):
    (game / "mods").mkdir()
    result = apply(game, lr(), tmp_path / "state.json")

    assert result.status == PatchStatus.APPLIED, result.detail
    home = game / "mods" / "lr-engine-fixes"
    for name in ("lr_engine_fixes.asi", "lr-engine-fixes.ini", "LICENSE-MinHook.txt"):
        assert (home / name).is_file(), name
    assert not (game / "addons").exists()


def test_revert_takes_what_it_wrote_while_running_and_leaves_the_players_ini(game, tmp_path):
    m, state = lr(), tmp_path / "state.json"
    assert apply(game, m, state).status == PatchStatus.APPLIED
    home = game / "addons" / "lr-engine-fixes"
    ini = home / "lr-engine-fixes.ini"
    ini.write_text(ini.read_text(encoding="utf-8").replace("GpuOverlap=1", "GpuOverlap=0"))
    (home / "lr-engine-fixes.log").write_text("on\n")
    (home / "shader-cache.bin").write_bytes(b"V\x01\x00\x00\x00\xff\xff\x00\x00")

    assert apply(game, m, state).status == PatchStatus.APPLIED
    assert "GpuOverlap=0" in ini.read_text(encoding="utf-8")

    undone = revert_patch(game, m, fixes(m), state)

    assert undone.ok, undone.detail
    assert not (home / "lr_engine_fixes.asi").exists()
    assert not (home / "lr-engine-fixes.log").exists()
    # a cache of what the add-on made, so it goes with it
    assert not (home / "shader-cache.bin").exists()
    assert "GpuOverlap=0" in ini.read_text(encoding="utf-8")


def test_the_shipped_ini_says_what_the_addon_reads():
    """
    every key, on by default, in the section the add-on reads. An ini that
    drifts still loads, it just quietly does nothing when somebody edits it
    """
    text = (ASSETS / "lr-engine-fixes.ini").read_text(encoding="utf-8")
    source = SOURCE.read_text(encoding="utf-8")
    keys = ("TextureStreaming", "ShaderCache", "PerFrameRewrites", "FramePacing", "GpuOverlap")
    for key in keys:
        assert f"\n{key}=1\n" in text
        assert f'L"{key}"' in source
    assert "[Fixes]" in text and 'L"Fixes"' in source
    assert set(re.findall(r"^(\w+)=", text, re.M)) == set(keys)


def test_whatever_the_settings_drawer_turns_on_in_saviors_it_steps_aside_for():
    """
    the drawer writes Savior's stutter and frame rate keys, and the add-on
    reads those same names to decide what to leave alone. A rename on either
    side would have both mods reworking the same texture upload
    """
    source = SOURCE.read_text(encoding="utf-8")
    written = {key for s in SAVIORS_SETTINGS for _, pairs in s.expand for key, _ in pairs}
    for key in ("DiscardFix", "ShaderThrottle", "UnlockFramerate"):
        assert key in written
        assert f'"{key}"' in source
    # the drawer doesn't offer these, but Savior's turns them on by itself
    for key in ("StagingUpload", "GpuSyncSkip"):
        assert f'"{key}"' in source


def test_revert_knows_what_it_writes_beside_itself():
    assert set(RUNTIME_LOGS["install_lr_engine_fixes"]) == {"lr-engine-fixes.log", "shader-cache.bin"}


def test_the_addon_is_32_bit_and_brings_no_d3d9_of_its_own():
    """
    NovaFix skips anything that isn't i386 without a word, and importing d3d9
    would load the system one ahead of NovaFix's
    """
    data = (ASSETS / "lr_engine_fixes.asi").read_bytes()
    pe = int.from_bytes(data[0x3C:0x40], "little")
    assert data[:2] == b"MZ" and data[pe:pe + 4] == b"PE\0\0"
    assert int.from_bytes(data[pe + 4:pe + 6], "little") == 0x14C

    try:
        dump = subprocess.run(["i686-w64-mingw32-objdump", "-p", str(ASSETS / "lr_engine_fixes.asi")],
                              capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("no mingw objdump to read the import table with")
    imports = {line.split(":", 1)[1].strip().lower() for line in dump.splitlines() if "DLL Name:" in line}
    assert imports <= {"kernel32.dll", "msvcrt.dll"}


def test_the_shipped_addon_is_built_from_this_source():
    """a log line only the current source has, so a stale .asi left in assets shows up here"""
    data = (ASSETS / "lr_engine_fixes.asi").read_bytes()
    line = "Savior's Patch is in but hasn't written its ini yet, so all of it counts as on"
    assert line in SOURCE.read_text(encoding="utf-8") and line.encode() in data
    # Savior's is told apart from other dinput8 loaders by naming its own ini
    assert b"SaviorsPatch.ini" in data
