import http.client
import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    sys.modules.setdefault("webview", None)
    spec = importlib.util.spec_from_file_location("shell_server_under_test", REPO_ROOT / "shell.py")
    shell = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shell)
    root = tmp_path_factory.mktemp("site")
    (root / "ui").mkdir()
    (root / "ui" / "index.html").write_text("hi")
    (root.parent / "secret.txt").write_text("nope")
    return shell.serve(root)


def get(port, path, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest("GET", path, skip_host=True)
    conn.putheader("Host", host or f"127.0.0.1:{port}")
    conn.endheaders()
    status = conn.getresponse().status
    conn.close()
    return status


def test_serves_the_ui(served):
    assert get(served, "/ui/index.html") == 200
    assert get(served, "/ui/index.html", host=f"localhost:{served}") == 200


@pytest.mark.parametrize("path", [
    "/../secret.txt",
    "/ui/%2e%2e/%2e%2e/secret.txt",
    "/%5C%5Cattacker%5Cshare%5Cx",   # \\attacker\share\x, the one that used to reach out over SMB
    "//attacker/share/x",
    "/C%3A%5CWindows%5Cwin.ini",
    "/ui/index.html%3A%3A%24DATA",   # an NTFS stream name, same colon rule
])
def test_paths_that_leave_the_folder_get_nothing(served, path):
    assert get(served, path) == 404


def test_other_host_names_are_turned_away(served):
    # what a DNS rebinding page would send after pointing its own name at 127.0.0.1
    assert get(served, "/ui/index.html", host=f"evil.example:{served}") == 403
