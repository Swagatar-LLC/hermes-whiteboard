"""Permission regressions against real disposable storage, under a permissive umask."""
import os
import stat
import sys
from types import ModuleType

import pytest

from test_tools import store


@pytest.fixture
def permissive_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    previous = os.umask(0)
    try:
        yield tmp_path / "hermes"
    finally:
        os.umask(previous)


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.parametrize("host_helper", [False, True])
def test_plugin_directory_is_private(permissive_profile, monkeypatch, host_helper):
    module = ModuleType("plugins.plugin_storage")
    path = permissive_profile / "plugin-data" / "whiteboard"

    def plugin_data_dir(name):
        assert name == "whiteboard"
        path.mkdir(parents=True, exist_ok=True, mode=0o755)
        return path

    if host_helper:
        module.plugin_data_dir = plugin_data_dir
    monkeypatch.setitem(sys.modules, "plugins.plugin_storage", module)
    assert store.data_dir() == path
    assert mode(path) == 0o700
    path.chmod(0o755)
    assert mode(store.data_dir()) == 0o700


@pytest.mark.parametrize("kind", ["boards", "inbox"])
@pytest.mark.parametrize("existing", [False, True])
def test_storage_directories_are_private(permissive_profile, tmp_path, kind, existing):
    root = tmp_path / "storage"
    root.mkdir()
    directory = root / kind
    if existing:
        directory.mkdir(mode=0o755)
    if kind == "boards":
        assert store.Boards(root).put({"id": "b1", "items": []})
    else:
        store.Inbox(root)
    assert mode(directory) == 0o700


@pytest.mark.parametrize("kind", ["links", "follow", "sharing", "inbox", "board"])
@pytest.mark.parametrize("existing", [False, True])
def test_storage_files_are_private_on_write(permissive_profile, tmp_path, kind, existing):
    root = tmp_path / "storage"
    root.mkdir()
    board = {"id": "b1", "items": []}
    entry = {"id": "w0123456789ab", "text": "private"}
    if kind == "links":
        obj = store.Links(root)
        path, write, read, expected = obj.path, lambda: obj.set({"b1": "chat:1"}), obj.all, {"b1": "chat:1"}
    elif kind == "follow":
        obj = store.Follow(root)
        expected = {"chats": {}, "delivered": {}, "told": {}, "aliases": {}}
        path, write, read = obj.path, lambda: obj.write(expected), obj.read
    elif kind == "sharing":
        obj = store.Boards(root)
        path, write, read, expected = obj.settings_path, lambda: obj.set_sharing(True), lambda: obj.sharing()["on"], True
    elif kind == "inbox":
        obj = store.Inbox(root)
        path, write, read, expected = obj.dir / (entry["id"] + ".json"), lambda: obj.put(entry), obj.list, [entry]
    else:
        obj = store.Boards(root)
        path, write, read, expected = obj.dir / "b1.json", lambda: obj.put(board), lambda: obj.get("b1"), board
    write()
    if existing:
        path.chmod(0o644)
        write()
    assert mode(path) == 0o600
    assert read() == expected
