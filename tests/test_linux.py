"""
the Linux side of what Windows has an API for: Steam's folders, a game running
under Proton, the desktop's own folders, the nxm handler
"""

import os
import subprocess
import sys

import pytest

from patcher import linux, nxm_registry, running, steam_locator

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

# conftest swaps it out before any test runs, so it's taken at import
ROOTS = steam_locator._linux_roots


def test_steam_is_found_once_however_many_links_lead_to_it(tmp_path):
    real = tmp_path / ".local/share/Steam"
    (real / "steamapps").mkdir(parents=True)
    (tmp_path / ".steam").mkdir()
    (tmp_path / ".steam/root").symlink_to(real)
    (tmp_path / ".steam/steam").symlink_to(real)

    assert ROOTS(tmp_path) == [real.resolve()]


def test_the_flatpaks_steam_counts_too(tmp_path):
    flatpak = tmp_path / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
    (flatpak / "steamapps").mkdir(parents=True)
    # links left behind by a Steam that's gone
    (tmp_path / ".steam").mkdir()
    (tmp_path / ".steam/root").symlink_to(tmp_path / "gone")

    assert ROOTS(tmp_path) == [flatpak.resolve()]


@pytest.fixture
def game(tmp_path):
    """a process whose command line reads the way Wine leaves a game's"""
    prefix = tmp_path / "pfx"
    (prefix / "dosdevices").mkdir(parents=True)
    (prefix / "dosdevices" / "s:").symlink_to(tmp_path / "steamapps")
    exe = tmp_path / "steamapps/common/FINAL FANTASY XIII/white_data/ffxiiiimg.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    started = []

    def start(argv0):
        process = subprocess.Popen([argv0, "-c", "import time; print(1, flush=True); time.sleep(60)"],
                                   executable=sys.executable, stdout=subprocess.PIPE,
                                   env={**os.environ, "WINEPREFIX": str(prefix)})
        process.stdout.readline()
        started.append(process)
        return process

    yield start, exe
    for process in started:
        process.kill()
        process.wait()
        process.stdout.close()


@pytest.mark.parametrize("spelled", ["Z:{unix}",
                                     "S:\\common\\FINAL FANTASY XIII\\white_data\\ffxiiiimg.exe"])
def test_a_game_under_proton_is_found_by_its_folder(game, monkeypatch, spelled):
    start, exe = game
    process = start(spelled.format(unix=str(exe).replace("/", "\\")))
    monkeypatch.setattr(linux, "ON_LINUX", True)

    assert (process.pid, "ffxiiiimg.exe") in running.processes()
    assert running.image_path(process.pid) == str(exe)
    assert running.running_from(exe.parents[1], exe) == "ffxiiiimg.exe"
    # a copy of the game somewhere else isn't this one
    assert running.running_from(exe.parents[2] / "ANOTHER", exe) == ""


def test_the_desktops_own_folders_are_read_not_guessed(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("HOME", "/home/someone")
    assert linux.user_dir("DOWNLOAD") is None
    (tmp_path / "user-dirs.dirs").write_text(
        '# a comment\nXDG_DOWNLOAD_DIR="$HOME/Téléchargements"\nXDG_PICTURES_DIR="$HOME/"\n',
        encoding="utf-8")

    assert str(linux.user_dir("DOWNLOAD")) == "/home/someone/Téléchargements"
    # the home folder itself is how it says there isn't one
    assert linux.user_dir("PICTURES") is None


def test_steam_never_inherits_the_appimages_own_environment(monkeypatch):
    started = {}
    monkeypatch.setenv("APPDIR", "/tmp/.mount_x")
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--x")
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setattr(linux.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(linux.subprocess, "Popen",
                        lambda argv, env, **kw: started.update(argv=argv, env=env, **kw))

    linux.open_steam("steam://rungameid/292120")

    assert started["argv"] == ["steam", "steam://rungameid/292120"]
    assert not {"APPDIR", "QTWEBENGINE_CHROMIUM_FLAGS"} & set(started["env"])
    assert started["env"]["LANG"] == "C.UTF-8" and started["start_new_session"]


@pytest.mark.parametrize("before", ["", "/opt/theirs"])
def test_libraries_the_appimage_added_stay_in_it(monkeypatch, before):
    """AppRun adds the few the system's missing, and says what was there before"""
    monkeypatch.setenv("ARMYOFONE_LD_LIBRARY_PATH", before)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/.mount_x/lib/libnss3.so")
    env = linux.host_env()
    assert env.get("LD_LIBRARY_PATH", "") == before
    assert "ARMYOFONE_LD_LIBRARY_PATH" not in env


def test_an_appimage_a_terminal_came_in_isnt_ours(monkeypatch, tmp_path):
    monkeypatch.setenv("APPIMAGE", "/opt/SomeTerminal.AppImage")
    monkeypatch.setenv("APPDIR", str(tmp_path))
    assert linux.appimage() is None
    monkeypatch.setenv("APPDIR", str(linux.Path(linux.__file__).resolve().parents[1]))
    assert str(linux.appimage()) == "/opt/SomeTerminal.AppImage"


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    """an xdg-mime that keeps its defaults in a dict"""
    defaults = {}

    def xdg_mime(*words):
        if words[0] == "query":
            return defaults.get(words[2], "")
        defaults[words[2]] = words[1]
        return ""
    monkeypatch.setattr(nxm_registry, "ON_LINUX", True)
    monkeypatch.setattr(nxm_registry, "available", lambda: True)
    monkeypatch.setattr(nxm_registry, "_xdg_mime", xdg_mime)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    return defaults


def test_nxm_links_are_taken_when_nobody_has_them(desktop, monkeypatch):
    monkeypatch.setattr(nxm_registry, "appimage", lambda: "/home/a b/50%$x.AppImage")
    result = nxm_registry.ensure_registered()

    assert result.ours and desktop[nxm_registry.SCHEME] == nxm_registry.ENTRY
    text = nxm_registry._entry_path().read_text()
    assert 'Exec="/home/a b/50%%\\\\$x.AppImage" --handle-nxm %u\n' in text
    assert nxm_registry.unregister().registered is False
    assert not nxm_registry._entry_path().exists()


def test_a_moved_appimage_fixes_its_own_entry(desktop, monkeypatch):
    monkeypatch.setattr(nxm_registry, "appimage", lambda: "/old/ArmyOfOne.AppImage")
    nxm_registry.ensure_registered()
    monkeypatch.setattr(nxm_registry, "appimage", lambda: "/new/ArmyOfOne.AppImage")
    nxm_registry.ensure_registered()
    assert "/new/ArmyOfOne.AppImage" in nxm_registry._entry_path().read_text()


def test_nxm_links_somebody_else_has_stay_theirs_until_asked(desktop):
    desktop[nxm_registry.SCHEME] = "vortex.desktop"

    assert nxm_registry.ensure_registered().ours is False
    assert not nxm_registry._entry_path().exists()
    assert nxm_registry.register(force=True).ours is True
    assert nxm_registry.unregister().owner == "vortex.desktop"
    assert desktop[nxm_registry.SCHEME] == "vortex.desktop"
