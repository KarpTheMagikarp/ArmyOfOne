"""the AppImage's parts that can go stale without a build to say so"""

import re
import subprocess
import sys

import pytest

from tools import build_appimage


def test_everything_the_window_needs_is_named():
    for name in build_appimage.APP:
        assert (build_appimage.REPO / name).exists(), name


def test_every_download_is_pinned():
    debs = [deb for debs in build_appimage.LIBRARIES.values() for deb in debs]
    for _, sha256 in (build_appimage.PYTHON, build_appimage.APPIMAGETOOL, build_appimage.RUNTIME, *debs):
        assert re.fullmatch(r"[0-9a-f]{64}", sha256)
    wheels = (build_appimage.PACKAGING / "requirements.txt").read_text()
    assert len(re.findall(r"^\S+==", wheels, re.M)) == len(re.findall(r"^\S+==\S+ \\\n    --hash=", wheels, re.M))


@pytest.mark.skipif(sys.platform == "win32", reason="AppRun is a shell script")
def test_apprun_adds_only_the_libraries_that_are_missing(tmp_path):
    """run for real, with a stand-in for Python that says what it was handed"""
    python = tmp_path / "python/bin/python3.12"
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\necho "$LD_LIBRARY_PATH|$ARMYOFONE_LD_LIBRARY_PATH|$QT_PLUGIN_PATH|$*"\n')
    python.chmod(0o755)
    run = tmp_path / "AppRun"
    run.write_text((build_appimage.PACKAGING / "AppRun").read_text())
    (tmp_path / "lib/libnobody-has-this.so.9").mkdir(parents=True)

    said = subprocess.run(["sh", str(run), "--doctor", "a b"], capture_output=True, text=True, check=True,
                          env={"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": "/theirs", "QT_PLUGIN_PATH": "/kde"})
    here = tmp_path.resolve()
    assert said.stdout.strip() == (f"{here}/lib/libnobody-has-this.so.9:/theirs|/theirs||"
                                   f"-E -s {here}/app/shell.py --doctor a b")
