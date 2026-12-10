"""
The mesh edits are imported by name the first time one's needed, which is
what the exe's analyser couldn't see. These pin the table they fill: every
module wrb names exists, and loading them gives :T a handler, the edit
Lightning's recipe hits first.
"""

import importlib.util
import sys

import pytest

from patcher.mods.hdmodels import wrb


def test_every_named_module_exists():
    for name in wrb.MODULES:
        assert importlib.util.find_spec(f"patcher.mods.hdmodels.{name}") is not None, name


def test_loading_fills_the_handler_table():
    wrb._loaded()
    assert 0x41B6A0 in wrb.HANDLERS


def test_a_missing_module_is_an_error_not_an_unported_edit(monkeypatch):
    # the frozen exe's failure: a module that isn't there used to be skipped,
    # leaving an empty table that read as "can't do yet"
    monkeypatch.setattr(wrb, "MODULES", wrb.MODULES + ("not_shipped",))
    monkeypatch.delattr(wrb._loaded, "done", raising=False)
    monkeypatch.delitem(sys.modules, "patcher.mods.hdmodels.not_shipped", raising=False)
    with pytest.raises(ModuleNotFoundError):
        wrb._loaded()
