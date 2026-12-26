"""
what Proton changes about a patched game: DLLs beside the exe it has to be told
to load, a 4GB patch it makes redundant, and mods' tools that need Wine
"""

import subprocess
import sys

import pytest

from patcher import engine, proton
from patcher.manifest import load_manifest
from patcher.paths import discover_manifests

EXE = "ffxiiiimg.exe"
REG = """WINE REGISTRY Version 2
;; All keys relative to \\\\User\\\\S-1-5-21-0-0-0-1000

#arch=win64

[Software\\\\Wine\\\\AppDefaults\\\\other.exe\\\\DllOverrides] 1797844426
#time=1dd912b950a9930
"version"="builtin"

[Volatile Environment] 1797844426
"USERNAME"="steamuser"
"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    """a Steam library with XIII and the prefix Proton made for it"""
    monkeypatch.setattr(proton, "ON_LINUX", True)
    monkeypatch.setattr(proton, "in_use", lambda prefix: False)
    manifest = load_manifest(discover_manifests()["ffxiii"])
    install = tmp_path / "steamapps/common/FINAL FANTASY XIII"
    home = (install / manifest.executable_relative_path).parent
    home.mkdir(parents=True)
    (home / EXE).write_bytes(b"MZ")
    prefix = tmp_path / "steamapps/compatdata/292120/pfx"
    prefix.mkdir(parents=True)
    (prefix / "user.reg").write_text(REG)
    return manifest, install, home, prefix / "user.reg", tmp_path / "store"


def test_a_mods_dll_is_told_to_load_and_let_go_of(world):
    manifest, install, home, reg, store = world
    (home / "version.dll").write_bytes(b"MZ")
    (home / "d3d9.dll").write_bytes(b"MZ")

    assert "version" in proton.settle(install, manifest, store)
    # for this game alone, and not d3d9, which Proton sets itself
    assert proton.read_overrides(reg.read_text(), EXE) == {"version": proton.OVERRIDE}
    assert proton.read_overrides(reg.read_text(), "other.exe") == {"version": "builtin"}
    assert proton.settle(install, manifest, store) == ""

    (home / "version.dll").unlink()
    (home / "dinput8.dll").write_bytes(b"MZ")
    proton.settle(install, manifest, store)
    assert proton.read_overrides(reg.read_text(), EXE) == {"dinput8": proton.OVERRIDE}

    assert proton.release(install, manifest, store) == ["dinput8"]
    assert proton.read_overrides(reg.read_text(), EXE) == {}
    assert reg.read_text().startswith(REG)


def test_shaders_get_a_compiler_that_can_build_them(world):
    """Wine's d3dcompiler_47 refuses ReShade's, Microsoft's 43 from Steam's DirectX step doesn't"""
    manifest, install, home, reg, store = world
    (home / "ReShade").mkdir()
    (home / "ReShade/d3d9.dll").write_bytes(b"MZ")
    system = reg.parent / "drive_c/windows/syswow64"
    system.mkdir(parents=True)
    copy = home / proton.COMPILER

    (system / "d3dcompiler_43.dll").write_bytes(b"MZ" + bytes(62) + b"Wine builtin DLL\0")
    assert "first launch" in proton.settle(install, manifest, store)
    assert not copy.exists()

    (system / "d3dcompiler_43.dll").write_bytes(b"MZ microsoft's")
    proton.settle(install, manifest, store)
    assert copy.read_bytes() == b"MZ microsoft's"
    assert proton.read_overrides(reg.read_text(), EXE) == {"d3dcompiler_47": proton.OVERRIDE}
    assert proton.settle(install, manifest, store) == ""

    # gone with what needed it, and by Revert, but never one a mod brought
    (home / "ReShade/d3d9.dll").unlink()
    proton.settle(install, manifest, store)
    assert not copy.exists() and proton.read_overrides(reg.read_text(), EXE) == {}
    (home / "ReShade/d3d9.dll").write_bytes(b"MZ")
    proton.settle(install, manifest, store)
    copy.write_bytes(b"MZ a mod's")
    proton.release(install, manifest, store)
    assert copy.read_bytes() == b"MZ a mod's"
    assert not (store / proton.MARK).exists()


def test_an_override_the_user_set_is_theirs(world):
    manifest, install, home, reg, store = world
    (home / "version.dll").write_bytes(b"MZ")
    reg.write_text(REG + f'\n{proton._section(EXE)} 1\n"version"="builtin"\n')
    before = reg.read_text()

    assert proton.settle(install, manifest, store) == ""
    assert proton.release(install, manifest, store) == []
    assert reg.read_text() == before


def test_a_prefix_in_use_is_left_for_next_time(world, monkeypatch):
    """its wineserver writes the file over when the game closes"""
    manifest, install, home, reg, store = world
    (home / "version.dll").write_bytes(b"MZ")
    monkeypatch.setattr(proton, "in_use", lambda prefix: True)
    assert "next time" in proton.settle(install, manifest, store)
    assert reg.read_text() == REG


def test_a_copy_outside_the_library_never_touches_the_real_prefix(world, tmp_path, monkeypatch):
    manifest, install, home, reg, store = world
    monkeypatch.setattr("patcher.steam_locator._linux_roots", lambda home=None: [tmp_path])
    copy = tmp_path / "a copy"
    beside = (copy / manifest.executable_relative_path).parent
    beside.mkdir(parents=True)
    (beside / "version.dll").write_bytes(b"MZ")
    proton.settle(copy, manifest, store)
    assert reg.read_text() == REG


@pytest.mark.parametrize("game", ["ffxiii", "ffxiii2", "ffxiii3"])
def test_the_4gb_patch_stays_off_and_holds_nothing_up(tmp_path, monkeypatch, game):
    from tests.helpers import make_fake_pe

    monkeypatch.setattr(proton, "ON_LINUX", True)
    manifest = load_manifest(discover_manifests()[game])
    exe = tmp_path / manifest.executable_relative_path
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(make_fake_pe(machine=0x014C))
    before = exe.read_bytes()

    results = {r.patch_id: r for r in engine.run_patches(tmp_path, manifest, {"flip_laa_flag"})}
    assert results["flip_laa_flag"].status == engine.PatchStatus.ALREADY_APPLIED
    assert "Proton" in results["flip_laa_flag"].detail
    assert exe.read_bytes() == before
    # which is what lets Launch show without it
    assert "flip_laa_flag" in engine.held_off(tmp_path, manifest)

    # one patched on Windows keeps its patch and whatever covers it
    from patcher.patch_ops import OPERATIONS
    exe.write_bytes(OPERATIONS["flip_laa_flag"](before))
    assert engine.proton_covers(tmp_path, manifest) == {}


@pytest.mark.skipif(sys.platform == "win32", reason="Linux paths")
def test_a_tools_arguments_are_spelled_for_windows(tmp_path):
    here = str(tmp_path / "a b" / "x.bin")
    assert proton.windows_path(here) == "Z:" + here.replace("/", "\\")
    assert proton.windows_path("-o" + here) == "-oZ:" + here.replace("/", "\\")
    for plain in ("/run", "-i", "zone\\z010.bin", "/nosuchroot/x"):
        assert proton.windows_path(plain) == plain
    assert proton.unix_paths("wrote Z:\\home\\me\\x.bin ok") == "wrote /home/me/x.bin ok"


@pytest.mark.skipif(sys.platform == "win32", reason="Linux only")
def test_only_a_real_windows_program_goes_through_wine(tmp_path, monkeypatch):
    monkeypatch.setattr(proton, "ON_LINUX", True)
    monkeypatch.setattr(proton, "wine", lambda: None)
    script, tool = tmp_path / "a.exe", tmp_path / "b.exe"
    script.write_text("#!/bin/sh\n")
    tool.write_bytes(b"MZ\0\0")
    assert proton.tool_command([str(script), "x"]) == ([str(script), "x"], None)
    with pytest.raises(OSError, match="needs Wine"):
        proton.tool_command([str(tool)])

    monkeypatch.setattr(proton, "wine", lambda: "/usr/bin/wine")
    monkeypatch.setattr(proton, "tool_prefix", lambda: tmp_path / "prefix")
    built = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: built.append(argv))
    argv, env = proton.tool_command([str(tool), "-x"])
    assert argv == ["/usr/bin/wine", proton.windows_path(str(tool)), "-x"]
    assert env["WINEPREFIX"] == str(tmp_path / "prefix") and built[0][1] == "wineboot"
