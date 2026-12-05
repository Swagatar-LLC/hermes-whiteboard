"""Real host policy + installer dry-run, with no CLI installation or live profile changes.

Run with the host's Python: python tests/trial_host_probe.py
Uses only a disposable HOME/HERMES_HOME under TMPDIR; needs the installed host.
"""
import hashlib
import io
import json
import os
from pathlib import Path

import re
import subprocess
import sys
import tempfile
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="whiteboard-host-policy-", dir=os.environ["TMPDIR"]) as scratch:
        home = Path(scratch)
        profile = home / ".hermes"
        env = {**os.environ, "HOME": scratch, "HERMES_HOME": str(profile), "HERMES_PYTHON": sys.executable}

        def run(*args, extra=None):
            result = subprocess.run(args, cwd=ROOT, env={**env, **(extra or {})},
                                    text=True, capture_output=True, timeout=120)
            print(result.stderr, end="")
            assert result.returncode == 0, result.stdout + result.stderr
            return result.stdout

        dry = run("bash", "scripts/trial-install.sh", "--dry-run")
        assert not (profile / "profiles").exists(), "dry-run created a target profile"
        assert "agent.disabled_toolsets" in dry
        assert "plugins enable whiteboard" in dry
        print("VERIFIED: installer dry-run generated commands; target profile absent")
        assert "--no-enable" in dry
        # Exercise the actual frozen install artifact, not just the current checkout.
        installer = (ROOT / "scripts/trial-install.sh").read_text()
        pinned = re.search(r"^PLUGIN_SHA=([0-9a-f]{40})$", installer, re.M)
        hashed = re.search(r"^PLUGIN_JS_SHA256=([0-9a-f]{64})$", installer, re.M)
        assert pinned is not None and hashed is not None
        sha, digest = pinned[1], hashed[1]
        plugin = profile / "plugins/whiteboard"
        plugin.mkdir(parents=True)
        archive = subprocess.check_output(["git", "archive", sha], cwd=ROOT)
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(plugin, filter="data")
        js = (plugin / "desktop/plugin.js").read_bytes()
        assert hashlib.sha256(js).hexdigest() == digest
        assert b"title, toolsets: ['web']," in js, "frozen plugin lacks explicit web pick"
        print(run("node", "--test", "--test-name-pattern", "T2", "tests/board.test.mjs",
                  extra={"WHITEBOARD_TEST_SOURCE": str(plugin / "desktop/plugin.js")}))
        print(f"VERIFIED: frozen artifact {sha}, plugin.js sha256 {digest}, T2 regression sets")
        profile.mkdir(exist_ok=True)
        config = profile / "config.yaml"
        config.write_text("plugins:\n  enabled: []\nmcp_servers: {}\n")
        extra = {"WHITEBOARD_TRIAL_DISCOVER": "1"}
        output = run(sys.executable, "scripts/trial-tool-policy.py", extra=extra)
        disabled = json.loads(output)
        assert "whiteboard" in disabled, disabled
        config.write_text("plugins:\n  enabled: []\nmcp_servers: {}\nagent:\n  disabled_toolsets: " + json.dumps(disabled) + "\n")
        assert json.loads(run(sys.executable, "scripts/trial-tool-policy.py", str(config), extra=extra)) == disabled
        print(f"VERIFIED: installed-plugin registration, {len(disabled)} disjoint groups, config read-back, every host pick + union")
        print(dry)


if __name__ == "__main__":
    main()
