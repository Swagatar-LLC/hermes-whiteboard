"""Disposable filesystem/config boundary; never load an installed Hermes profile."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def disposable_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "user" / ".hermes"))

    def path():
        return Path(os.environ["HERMES_HOME"]) / "config.yaml"

    def load():
        return json.loads(path().read_text()) if path().exists() else {}

    def save(value):
        path().parent.mkdir(parents=True, exist_ok=True)
        path().write_text(json.dumps(value))

    # This stands in for host config I/O only; board/export/API code runs unchanged.
    monkeypatch.setitem(sys.modules, "hermes_cli.config", SimpleNamespace(load_config=load, save_config=save))
