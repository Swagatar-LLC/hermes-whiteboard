"""HTTP guardrails; all storage is disposable, never a running Hermes host."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def api(monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    spec = importlib.util.spec_from_file_location("whiteboard_api_test", ROOT / "dashboard/plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"]) as directory:
        monkeypatch.setenv("HERMES_HOME", directory)
        app = FastAPI()
        app.include_router(module.router)
        with TestClient(app) as client:
            yield client, module


def board():
    return {"id": "b1", "name": "Useful board", "items": [{"id": "n1", "kind": "note", "x": 1, "y": 2, "text": "Plan", "origin": {"kind": "person"}, "influences": ["agent"], "run": {"sessionId": "s:1", "state": "done"}}], "sessions": [{"sessionId": "s:1", "profile": "whiteboard-agent", "title": "WB · Plan", "at": 1, "route": {"profile": "whiteboard-agent", "gatewayId": "local"}}], "links": [], "view": {"x": 0, "y": 0, "zoom": 1}, "unexpected": "drop"}


@pytest.mark.parametrize("method,path,limit", [(method, path, 65536) for method, path in [("GET", "/settings"), ("PUT", "/settings"), ("GET", "/boards"), ("GET", "/boards/b1"), ("GET", "/inbox"), ("DELETE", "/boards/b1"), ("POST", "/inbox/w0123456789ab/ack"), ("POST", "/runs/context"), ("POST", "/sharing"), ("GET", "/sharing"), ("POST", "/links"), ("POST", "/boards/prune"), ("GET", "/kanban/boards"), ("GET", "/kanban/board/plan"), ("POST", "/kanban/cards")]] + [("PUT", "/boards/b1", 2 * 1024**2), ("POST", "/picked-file/write", 8 * 1024**2)])
def test_streaming_limits_before_parsing(api, method, path, limit):
    client, _ = api
    assert client.request(method, path, content=b"x" * (limit + 1)).status_code == 413


def test_deep_json_and_invalid_json(api):
    client, _ = api
    for content in [b'{"x":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}', b'{bad', b'[]', b'{"x":NaN}']:
        assert client.post("/sharing", content=content).status_code == 422


@pytest.mark.parametrize("change", [{"items": [{}] * 601}, {"name": "x" * 4001}, {"items": [{"id": "../bad"}]}, {"items": [{"id": "n", "text": 5}]}, {"sessions": [{"sessionId": "bad/id"}]}, {"links": [{}] * 61}, {"view": []}, {"view": {"zoom": "bad"}}, {"sessions": [{"sessionId": "s", "route": []}]}, {"items": [{"id": "n", "run": []}]}, {"items": [{"id": "n", "origin": {"kind": []}}]}, {"items": [{"id": "n", "reason": "x" * 4001}]}])
def test_invalid_board_shapes(api, change):
    client, _ = api
    assert client.put("/boards/b1", json={**board(), **change}).status_code == 422


def test_valid_items_over_limit_are_refused(api):
    client, _ = api
    assert client.put("/boards/b1", json={**board(), "items": [{"id": f"n{i}", "kind": "note", "x": 0, "y": 0} for i in range(601)]}).status_code == 422


def test_count_guards_before_storage(api):
    from fastapi import HTTPException
    _, module = api
    with pytest.raises(HTTPException):
        module.validation.links({f"b{i}": "session" for i in range(61)})
    with pytest.raises(HTTPException):
        module.validation.array(["b"] * 1001, 1000)


@pytest.mark.parametrize("path,payload", [("/links", {"links": {"b": "bad/id"}}), ("/links", {"links": {f"b{i}": "s" for i in range(61)}}), ("/sharing", {"on": "false"}), ("/boards/prune", {"keep": ["b"] * 1001}), ("/runs/context", {"profile": "../bad", "board": "b"}), ("/kanban/cards", {"board": "b", "cards": ["bad"]}), ("/picked-file/write", {"path": [], "text": "data"})])
def test_route_shapes(api, path, payload):
    client, _ = api
    assert client.post(path, json=payload).status_code == 422


def test_exact_limits_are_inclusive(api):
    client, _ = api
    payload = b'{"on":false}'
    assert client.post("/sharing", content=payload + b' ' * (65536 - len(payload))).status_code == 200
    value = {**board(), "items": [{"id": "n1", "text": "x" * 4000}]}
    payload = json.dumps(value).encode()
    assert client.put("/boards/b1", content=payload + b' ' * (2 * 1024**2 - len(payload))).status_code == 200


def test_mounted_route_keeps_board_limit(api):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    _, module = api
    app = FastAPI()
    app.include_router(module.router, prefix="/api/plugins/whiteboard")
    value = {**board(), "items": [{"id": f"n{i}", "text": "x" * 4000} for i in range(20)]}
    with TestClient(app) as client:
        assert client.put("/api/plugins/whiteboard/boards/b1", json=value).status_code == 200


def test_settings_and_export_roundtrip(api):
    client, module = api
    home = module._store().hermes_home()
    root = home.parent / (home.name + "-exports")
    root.mkdir()
    try:
        defaults = client.get("/settings").json()
        assert defaults["exportRoots"] == []
        assert defaults["agentProfile"] == "whiteboard-agent"
        target = root / "notes.md"
        assert client.post("/picked-file/write", json={"path": str(target), "text": "Notes"}).json()["ok"] is False
        wanted = {"boardStore": "", "exportRoots": [str(root)], "agentProfile": "whiteboard-agent"}
        assert client.put("/settings", json=wanted).status_code == 200
        assert client.get("/settings").json() == wanted
        assert client.post("/picked-file/write", json={"path": str(target), "text": "# Notes\nUseful text"}).json()["ok"] is True
        assert target.read_text() == "# Notes\nUseful text"
        assert client.put("/settings", json={"exportRoots": "bad"}).status_code == 422
    finally:
        import shutil
        shutil.rmtree(root)


def test_useful_links_prune_ack_and_kanban(api, monkeypatch):
    from types import SimpleNamespace
    client, module = api
    assert client.post("/links", json={"links": {"b1": "session:1"}}).json() == {"stored": 1}
    assert module._store().Links().all() == {"b1": "session:1"}
    assert client.post("/inbox/w0123456789ab/ack").json() == {"removed": False}
    assert client.post("/inbox/bad/ack").status_code == 422
    for bid in ("b1", "b2"):
        assert client.put("/boards/" + bid, json={**board(), "id": bid}).json()["stored"]
    assert client.post("/boards/prune", json={"keep": ["b1"]}).json() == {"removed": 1}
    assert [b["id"] for b in client.get("/boards").json()["boards"]] == ["b1"]
    monkeypatch.setattr(module, "_kanban", lambda: SimpleNamespace(boards=lambda: {"boards": ["plan"]}, read_board=lambda slug: {"slug": slug}, create_cards=lambda slug, cards, start: {"slug": slug, "cards": cards, "start": start}))
    cards = [{"key": "n1", "title": "Make a plan", "body": "Useful details"}]
    assert client.get("/kanban/boards").json() == {"boards": ["plan"]}
    assert client.get("/kanban/board/plan").json() == {"slug": "plan"}
    assert client.post("/kanban/cards", json={"board": "plan", "cards": cards, "start": False}).json() == {"slug": "plan", "cards": cards, "start": False}


def test_runs_context_creates_only_requested_disposable_folder(api, monkeypatch):
    import sys
    from types import SimpleNamespace
    client, module = api
    home = module._store().hermes_home()
    profile = home / "profiles" / "whiteboard-agent"
    profile.mkdir(parents=True)
    monkeypatch.setitem(sys.modules, "hermes_cli.profiles", SimpleNamespace(profile_exists=lambda name: name == "whiteboard-agent", get_profile_dir=lambda name: profile))
    response = client.post("/runs/context", json={"profile": "whiteboard-agent", "board": "b1"})
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert Path(response.json()["cwd"]).is_dir()
    assert Path(response.json()["cwd"]).is_relative_to(profile)


def test_board_boundary_and_provenance_roundtrip(api):
    client, _ = api
    value = {**board(), "items": [{"id": f"n{i}", "text": "x" * 4000, "origin": {"kind": "agent", "ref": "source"}} for i in range(600)], "fromKanban": {"slug": "plan", "name": "Imported"}, "chat": {"id": "chat:1"}, "proposals": [{"id": "pr1", "from": "Ask result", "summary": "Suggestion", "items": []}]}
    # The shape limit is independent of the byte cap: first use short text.
    for item in value["items"]:
        item["text"] = "A useful task"
    assert client.put("/boards/b1", json=value).json() == {"stored": True}
    saved = client.get("/boards/b1").json()
    assert len(saved["items"]) == 600
    for key in ("fromKanban", "chat", "proposals", "sessions"):
        assert saved[key] == value[key]
    assert client.put("/boards/other", json=value).status_code == 422
    assert client.delete("/boards/bad.id").status_code == 422


def test_streaming_without_content_length_stops_before_decode(api, monkeypatch):
    import asyncio
    from starlette.requests import Request
    _, module = api
    chunks = [b"x" * 32768, b"x" * 32768, b"x", b"never read"]
    count = 0
    async def receive():
        nonlocal count
        chunk = chunks[count]
        count += 1
        return {"type": "http.request", "body": chunk, "more_body": count < len(chunks)}
    request = Request({"type": "http", "method": "DELETE", "headers": []}, receive)
    monkeypatch.setattr(module.validation.json, "loads", lambda *a, **k: pytest.fail("decoded an oversized body"))
    with pytest.raises(Exception) as error:
        asyncio.run(module.validation.read_body(request, 65536))
    assert error.value.status_code == 413
    assert count == 3


def test_depth_scanner_handles_escaped_delimiters_before_decode(api, monkeypatch):
    client, module = api
    # Brackets inside JSON strings are not nesting.
    assert client.put("/boards/b1", json={**board(), "name": '[\\\"' * 1000}).status_code == 200
    original = module.validation.json.loads
    calls = []
    def loads(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)
    monkeypatch.setattr(module.validation.json, "loads", loads)
    response = client.put("/boards/b1", content=b'{"x":' + b'[' * 33 + b'0' + b']' * 33 + b'}')
    assert response.status_code == 422
    assert calls == []


@pytest.mark.parametrize("change,path", [
    ({"updatedAt": "yesterday"}, "updatedAt"),
    ({"createdAt": True}, "createdAt"),
    ({"updatedAt": None}, "updatedAt"),
    ({"items": [{"id": "n", "progress": "running"}]}, "items[0].progress"),
    ({"items": [{"id": "n", "kind": []}]}, "items[0].kind"),
    ({"items": [{"id": "n", "kind": "alien"}]}, "items[0].kind"),
    ({"items": [{"id": "n", "frame": []}]}, "items[0].frame"),
    ({"items": [{"id": "n", "flags": "unsafe"}]}, "items[0].flags"),
    ({"items": [{"id": "n", "progress": {"state": {}}}]}, "items[0].progress.state"),
    ({"items": [{"id": "n", "points": [[0, True]]}]}, "items[0].points[0][1]"),
    ({"items": [{"id": "n", "kind": "group"}]}, "items[0].kind"),
    ({"items": [{"id": "n", "sources": {}}]}, "items[0].sources"),
    ({"items": [{"id": "n", "points": ["bad"]}]}, "items[0].points[0]"),
    ({"items": [{"id": "n", "run": {"at": "yesterday"}}]}, "items[0].run.at"),
    ({"items": [{"id": "n", "chat": []}]}, "items[0].chat"),
    ({"items": [{"id": "n", "view": "bad"}]}, "items[0].view"),
    ({"items": [{"id": "n", "fromKanban": []}]}, "items[0].fromKanban"),
])
def test_invalid_renderer_data_has_useful_path(api, change, path):
    client, _ = api
    response = client.put("/boards/b1", json={**board(), **change})
    assert response.status_code == 422
    assert path in response.json()["detail"]
    assert client.get("/boards").json() == {"boards": []}


@pytest.mark.parametrize("field", ["createdAt", "updatedAt", "at", "timestamp"])
def test_nested_nonfinite_and_boolean_timestamps(api, field):
    client, _ = api
    for raw in ('true', '1e999', '"yesterday"'):
        response = client.put("/boards/b1", content='{"id":"b1","items":[{"id":"n","run":{"' + field + '":' + raw + '}}]}')
        assert response.status_code == 422
        assert field in response.json()["detail"]


def test_useful_metadata_remains_projectable(api):
    client, module = api
    value = board()
    value.update(createdAt=0, updatedAt=2, chat={"id": "chat:1"}, fromKanban={"slug": "plan"})
    value["items"][0].update(progress={"state": "running", "at": 1}, sources=["https://example.com"], run={"sessionId": "s:1", "at": 1})
    value["items"].append({"id": "ink1", "kind": "ink", "points": [[0, 0], [3, 4]]})
    value["items"].append({"id": "legacy", "text": "Coordinates and kind optional"})
    assert client.put("/boards/b1", json=value).status_code == 200
    assert client.get("/boards").status_code == 200
    assert client.post("/sharing", json={"on": True}).status_code == 200
    assert module._store().Boards(shared=True).get("b1")["notes"][0]["status"] == "running"


@pytest.mark.parametrize("case", ["missing", "file", "protected", "nonempty", "relative", "traversal", "null-byte"])
def test_invalid_settings_are_422_without_changes(api, case):
    client, module = api
    home = module._store().hermes_home()
    original = client.get("/settings").json()
    with tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"]) as directory:
        target = Path(directory)
        if case == "missing":
            target /= "missing"
        elif case == "file":
            target /= "file"
            target.write_text("not a directory")
        elif case == "protected":
            target = home
        elif case == "relative":
            target = Path("relative")
        elif case == "traversal":
            target = target / ".." / "escaped"
        elif case == "null-byte":
            target = str(target) + "\x00"
        else:
            assert client.put("/boards/b1", json=board()).status_code == 200
        response = client.put("/settings", json={**original, "boardStore": str(target)})
        assert response.status_code == 422
        assert client.get("/settings").json() == original


@pytest.mark.parametrize("error", [ValueError("Settings read-back failed"), OSError("disk write failed"), RuntimeError("unexpected")])
def test_unexpected_settings_errors_are_not_hidden(api, monkeypatch, error):
    client, module = api
    def fail(value):
        raise error
    monkeypatch.setattr(module._store(), "set_settings", fail)
    with pytest.raises(type(error), match=str(error)):
        client.put("/settings", json={})


def test_canonical_board_roundtrip_without_sharing(api):
    client, _ = api
    value = board()
    assert client.put("/boards/b1", json=value).json() == {"stored": True}
    saved = client.get("/boards/b1").json()
    assert saved == {k: v for k, v in value.items() if k != "unexpected"}
    assert client.get("/boards").json() == {"boards": [saved]}
    assert client.post("/sharing", json={"on": False}).status_code == 200
    assert client.get("/boards/b1").json() == saved
    assert client.delete("/boards/b1").json() == {"removed": True}
    assert client.get("/boards/b1").status_code == 404
