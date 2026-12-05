"""Exercise the route dependency contract and CI's no-skips policy."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_dashboard_route_executes(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import importlib.util

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    spec = importlib.util.spec_from_file_location(
        "whiteboard_ci_routes", Path(__file__).resolve().parents[1] / "dashboard/plugin_api.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router)
    with TestClient(app) as client:
        response = client.post("/sharing", json={"on": True})
        assert response.status_code == 200
        assert response.json()["on"] is True
        response = client.get("/inbox")
        assert response.status_code == 200
        assert response.json()["entries"] == []


@pytest.mark.parametrize("source", [
    'import pytest\npytest.skip("collection skip", allow_module_level=True)\n',
    'import pytest\ndef test_skip():\n    pytest.skip("runtime skip")\n',
])
def test_ci_rejects_skipped_tests(tmp_path, source):
    (tmp_path / "test_probe.py").write_text(source)
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent),
           "PYTEST_ADDOPTS": "", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "ci_no_skips", "-q", str(tmp_path)],
        env=env, text=True, capture_output=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "CI forbids skipped tests" in result.stdout
