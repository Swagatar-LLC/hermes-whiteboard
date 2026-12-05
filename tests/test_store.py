"""Canonical storage integration, using disposable profile homes only."""
import json
import pytest
from test_tools import store, tools
from hermes_whiteboard_under_test import follow


@pytest.fixture
def profile(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


def test_profiles_settings_and_custom_store(profile, tmp_path, monkeypatch):
    custom = tmp_path / "custom"
    custom.mkdir()
    wanted = {"boardStore": str(custom), "exportRoots": [str(custom)], "agentProfile": "web-agent"}
    assert store.set_settings(wanted) == wanted
    assert store.settings() == wanted
    value = {"id": "b1", "items": [], "name": "Profile one"}
    assert store.Boards().put(value)
    assert json.loads((custom / "hermes-whiteboard" / "b1.json").read_text()) == value
    with pytest.raises(ValueError, match="no files were moved"):
        store.set_settings({**wanted, "boardStore": ""})
    second = profile / "profiles" / "other"
    second.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(second))
    assert store.settings()["boardStore"] == ""
    assert store.Boards().all() == []
    store.Boards().put({"id": "b1", "items": [], "name": "Profile two"})
    monkeypatch.setenv("HERMES_HOME", str(profile))
    assert store.Boards().get("b1") == value


@pytest.mark.parametrize("custom", [False, True])
def test_directory_swap_refused_for_every_board_operation(profile, tmp_path, custom):
    external = tmp_path / "custom"
    external.mkdir()
    if custom:
        store.set_settings({"boardStore": str(external), "exportRoots": [], "agentProfile": "whiteboard-agent"})
    boards = store.Boards()
    boards.put({"id": "b1", "items": []})
    original = boards.dir
    moved = original.with_name(original.name + "-saved")
    original.rename(moved)
    original.symlink_to(moved, target_is_directory=True)
    for operation in [lambda: boards.put({"id": "b1", "items": []}), lambda: boards.get("b1"), boards.all, lambda: boards.remove("b1"), lambda: boards.prune([])]:
        with pytest.raises(OSError):
            operation()
    assert (moved / "b1.json").exists()


def test_canonical_chat_projection_and_retention(profile):
    boards = store.Boards()
    board = {"id": "b1", "name": "Plan", "chat": {"id": "session:1"}, "items": [
        {"id": "f1", "kind": "frame", "title": "Next", "origin": {"kind": "person"}},
        {"id": "n1", "kind": "note", "frame": "f1", "text": "Task", "origin": {"kind": "person"}, "influences": ["agent"]},
        {"id": "r1", "kind": "result", "for": "n1", "title": "Done", "text": "Evidence", "origin": {"kind": "result"}}],
        "changes": [{"id": "n1", "kind": "changed", "text": "Task", "at": 1, "origin": {"kind": "agent"}, "influences": ["result"]}]}
    boards.put(board)
    assert not json.loads(tools.whiteboard_list({}))["ok"]
    boards.set_sharing(True)
    read = json.loads(tools.whiteboard_read({"board": "b1"}, session_id="session:1"))
    assert read["linked_to_this_chat"]
    assert read["notes"][0]["text"] == "> Task"
    assert read["notes"][0]["section"] == "> Next"
    assert read["notes"][0]["result"] == "> Done: Evidence"
    state = {"told": {}, "delivered": {}}
    context = follow._context("session:1", ["b1"], state)
    assert "origin: agent" in context and "influences: result" in context
    boards.set_sharing(False)
    assert boards.get("b1") == board
    assert follow._context("session:1", ["b1"], state) == ""
    assert list(boards.dir.glob("*.json")) == [boards.dir / "b1.json"]


def test_legacy_preserved_and_inbox_limits(profile):
    boards = store.Boards()
    legacy = {"id": "old", "notes": [{"id": "n1", "text": "Preserve"}]}
    boards.put(legacy)
    assert boards.prune([]) == 0
    assert boards.put({"id": "old", "items": []})
    backups = list(boards.dir.glob(".legacy-old-*.json"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text()) == legacy
    assert boards.get("old") == {"id": "old", "items": []}
    inbox = store.Inbox()
    for entry in [{"id": "../bad"}, {"id": "w0123456789ab", "text": "é" * 32768}]:
        with pytest.raises(ValueError):
            inbox.put(entry)
    for i in range(55):
        inbox.put({"id": f"w{i:012x}"})
    assert len(inbox.list()) == 50
    with pytest.raises(ValueError):
        store.Links().set({f"b{i}": "s" for i in range(61)})
    assert store.Links().set({"b1": "bad/id", "b2": "session:1"}) == 1


def test_default_store_isolation(profile, monkeypatch):
    first = {"id": "b1", "items": [], "name": "First profile"}
    store.Boards().put(first)
    second = profile / "profiles" / "second"
    second.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(second))
    assert store.Boards().all() == []
    store.Boards().put({**first, "name": "Second profile"})
    monkeypatch.setenv("HERMES_HOME", str(profile))
    assert store.Boards().get("b1") == first


def test_settings_protect_hermes_root_directly(profile):
    with pytest.raises(ValueError, match="outside Hermes"):
        store.set_settings({"boardStore": str(profile), "exportRoots": [], "agentProfile": "web-agent"})


def test_historical_metadata_does_not_break_listing_or_projection(profile):
    board = {"id": "old", "updatedAt": "old timestamp", "items": [{"id": "n", "kind": "note", "text": "Kept", "progress": "running"}]}
    store.Boards().put(board)
    assert store.Boards().all() == [board]
    assert store.Boards(shared=True).get("old")["notes"][0]["text"] == "Kept"
