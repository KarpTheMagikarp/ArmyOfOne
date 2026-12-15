import logging

from patcher.logging_setup import Scrubbed

HOME = "C:\\Users\\Cody"


def line(message, *args):
    record = logging.LogRecord("t", logging.INFO, "", 0, message, args, None)
    return Scrubbed("%(message)s", home=HOME).format(record)


def test_an_nxm_link_keeps_the_mod_but_not_the_account():
    out = line("nxm callback received: %s",
               "nxm://finalfantasy13/mods/23/files/99?key=AbC123&expires=1759690588&user_id=4242")
    assert out == "nxm callback received: nxm://finalfantasy13/mods/23/files/99?key=...&expires=...&user_id=..."


def test_the_windows_user_folder_comes_out_however_its_written():
    assert line("opened C:\\Users\\Cody\\Downloads\\mod.zip") == "opened %USERPROFILE%\\Downloads\\mod.zip"
    assert line("c:/users/cody/AppData/x") == "%USERPROFILE%/AppData/x"
    assert line("%r", ["C:\\Users\\Cody\\x"]) == "['%USERPROFILE%\\\\x']"


def test_a_longer_name_that_starts_the_same_is_someone_else():
    assert line("C:\\Users\\CodyLe\\x") == "C:\\Users\\CodyLe\\x"


def test_a_traceback_gets_the_same_treatment():
    try:
        raise OSError("C:\\Users\\Cody\\Saved Games is locked")
    except OSError:
        import sys
        record = logging.LogRecord("t", logging.ERROR, "", 0, "boom", (), sys.exc_info())
    assert "Cody" not in Scrubbed("%(message)s", home=HOME).format(record)
