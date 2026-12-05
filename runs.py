"""Board run folders in an existing, explicitly selected agent profile."""

import re
from pathlib import Path


def run_context(profile, board_id):
    if not isinstance(profile, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", profile) or profile.lower() == "default":
        return {"ok": False, "error": "A dedicated agent profile is required."}
    if not isinstance(board_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", board_id):
        return {"ok": False, "error": "Invalid board id."}
    from hermes_cli.profiles import get_profile_dir, profile_exists

    if not profile_exists(profile):
        return {"ok": False, "error": f"Profile '{profile}' does not exist."}
    home = Path(get_profile_dir(profile))
    root = home / "plugin-data" / "whiteboard" / "runs"
    cwd = root / board_id
    # Do not follow a replaced plugin-data/runs directory out of the profile.
    if not cwd.resolve().is_relative_to(home.resolve()):
        return {"ok": False, "error": "Run folder escapes the agent profile."}
    cwd.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "root": str(root), "cwd": str(cwd)}
