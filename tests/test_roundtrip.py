"""Synthetic renderer integration; only config I/O uses conftest's host stub."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from test_api import api  # noqa: F401 -- reuse the disposable real FastAPI fixture


def test_renderer_migration_save_and_export(api):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the real renderer integration")
    client, module = api
    mirror = {"id": "legacy1", "name": "Original chat mirror", "notes": [{"id": "n1", "text": "Historical mirror"}]}
    module._store().Boards().put(mirror)

    class Bridge(BaseHTTPRequestHandler):
        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            response = client.request(self.command, self.path, content=body,
                                      headers={"content-type": "application/json"})
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

        do_GET = do_PUT = do_POST = forward

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Bridge)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = subprocess.run(
            [node, str(Path(__file__).with_name("renderer_roundtrip.cjs")),
             f"http://127.0.0.1:{server.server_port}"],
            capture_output=True, text=True, timeout=30, check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        evidence = json.loads(result.stdout)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    saved = client.get("/boards/legacy1").json()
    assert saved == evidence["saved"]
    home = module._store().hermes_home()
    board_file = home / "plugin-data/whiteboard/boards/legacy1.json"
    assert json.loads(board_file.read_text()) == saved
    backups = list(board_file.parent.glob(".legacy-legacy1-*.json"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text()) == mirror
    assert "notes" not in saved  # canonical renderer board, not a chat projection
    assert saved["items"][0]["run"]["sessionId"] == "session:1"
    assert saved["changes"]  # labels/history survive validation and disk persistence
    assert client.get("/boards").json() == {"boards": [saved]}
    assert client.get("/sharing").json()["on"] is False
    assert client.get("/settings").json()["agentProfile"] == "roundtrip-agent"
    config = json.loads((home / "config.yaml").read_text())
    assert config["plugins"]["entries"]["whiteboard"]["settings"]["agentProfile"] == "roundtrip-agent"

    with tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"]) as directory:
        root = Path(directory)
        allowed = root / "exports"
        allowed.mkdir()
        assert not allowed.is_relative_to(home)
        settings = {**client.get("/settings").json(), "exportRoots": [str(allowed)]}
        assert client.put("/settings", json=settings).status_code == 200
        assert client.get("/settings").json() == settings
        text = "# Migration evidence\nEdited through renderer\n"
        target = allowed / "board.md"
        assert client.post("/picked-file/write", json={"path": str(target), "text": text}).json()["ok"] is True
        assert target.read_text() == text
        outside = root / "denied.md"
        assert client.post("/picked-file/write", json={"path": str(outside), "text": text}).json()["ok"] is False
        assert not outside.exists()
