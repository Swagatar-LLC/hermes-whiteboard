"""Canonical profile-scoped boards and the chat inbox, links and follow state.

Boards default to ``<profile home>/plugin-data/whiteboard/boards``; settings can
select an existing external directory. Chat readers project canonical items in
memory, never maintain mirrored files. Disabling sharing preserves every board.
Legacy note-shaped boards remain readable; canonical replacements preserve hidden
backups. Proposals only enter the inbox until the person accepts them.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

BOARD_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_CHATS = 60
_MAX_ALIASES = 200
ENTRY_ID = re.compile(r"^w[0-9a-f]{12}$")
_MAX_INBOX = 50


def data_dir() -> Path:
    try:
        from plugins.plugin_storage import plugin_data_dir
        path = plugin_data_dir("whiteboard")
    except Exception:
        home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
        path = home / "plugin-data" / "whiteboard"
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def hermes_home() -> Path:
    """The Hermes home folder this plugin's data lives in."""
    return data_dir().parent.parent


def _write_json(path: Path, value) -> None:
    import tempfile
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _config():
    from hermes_cli.config import load_config, save_config
    return load_config, save_config


def settings() -> dict:
    load_config, _ = _config()
    raw = load_config().get("plugins", {}).get("entries", {}).get("whiteboard", {}).get("settings", {})
    return {"boardStore": raw.get("boardStore", ""), "exportRoots": raw.get("exportRoots", []),
            "agentProfile": raw.get("agentProfile", "whiteboard-agent")}


class InvalidSettings(ValueError):
    pass


def set_settings(value: dict) -> dict:
    from contextlib import ExitStack
    load_config, save_config = _config()
    # Reject symlink components using the export descriptor walk.
    picked = _picked()
    for raw in [value.get("boardStore", ""), *value.get("exportRoots", [])]:
        if not raw:
            continue
        try:
            path = picked._path(raw)
            if any(path.is_relative_to(root) for root in picked._protected(hermes_home())):
                raise ValueError("Custom storage and export roots must be outside Hermes home")
            with ExitStack() as stack:
                picked._external_directory(path, hermes_home(), stack)
        except (ValueError, OSError) as error:
            raise InvalidSettings(str(error)) from None
    current = settings()
    if value.get("boardStore", "") != current["boardStore"] and Boards().all():
        raise InvalidSettings("Move or remove existing boards before changing the board store; no files were moved")
    config = load_config()
    config.setdefault("plugins", {}).setdefault("entries", {}).setdefault("whiteboard", {})["settings"] = value
    save_config(config)
    result = settings()
    if result != value:
        raise ValueError("Settings read-back failed")
    return result


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def projection(board: dict) -> dict:
    """Read-only chat view of canonical items; legacy note-shaped boards still work."""
    if not isinstance(board.get("items"), list):
        return board
    items = board["items"]
    lookup = {i.get("id"): i for i in items}
    notes = []
    for item in items:
        if item.get("kind") != "note":
            continue
        note = dict(item)
        note["section"] = lookup.get(item.get("frame"), {}).get("title")
        progress = item.get("progress")
        note["status"] = progress.get("state") if isinstance(progress, dict) else None
        result = next((i for i in items if i.get("kind") == "result" and i.get("for") == item.get("id")), None)
        if result:
            note["result"] = f"{result.get('title', '')}: {result.get('text', '')}"
        notes.append(note)
    chat = board.get("chat")
    return {**board, "notes": notes,
            "sections": [i for i in items if i.get("kind") in {"frame", "waypoint"}],
            "chat": chat.get("id") if isinstance(chat, dict) else chat}


def _picked():
    try:
        from . import picked
        return picked
    except ImportError:
        import importlib.util
        spec = importlib.util.spec_from_file_location("hermes_whiteboard_picked", Path(__file__).with_name("picked.py"))
        picked = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(picked)
        return picked


class Boards:
    """Canonical profile-scoped boards. Chat projections never create mirror files."""

    def __init__(self, root: Path | None = None, *, shared: bool = False):
        self.root = root or data_dir()
        custom = settings()["boardStore"] if root is None else ""
        self.base = _picked()._path(custom) if custom else self.root
        self.dir = self.base / ("hermes-whiteboard" if custom else "boards")
        self.custom = bool(custom)
        self.shared = shared
        self.settings_path = self.root / "sharing.json"

    def _directory(self, stack):
        picked = _picked()
        parent = picked._external_directory(self.base, hermes_home(), stack) if self.custom else picked._directory(self.root, stack)
        name = "hermes-whiteboard" if self.custom else "boards"
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
        fd = picked._directory(self.dir, stack, parent, [name])
        os.fchmod(fd, 0o700)
        if self.custom:
            marker = ".whiteboard-store"
            try:
                raw = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            except FileNotFoundError:
                if os.listdir(fd):
                    raise ValueError("Custom board directory is not an owned whiteboard store")
                raw = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
                with os.fdopen(raw, "w") as stream:
                    stream.write("hermes-whiteboard:1\n")
            else:
                import stat
                with os.fdopen(raw, "r") as stream:
                    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode) or stream.read(64) != "hermes-whiteboard:1\n":
                        raise ValueError("Invalid whiteboard store marker")
        return fd

    def _read(self, fd, name):
        import stat
        try:
            raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(raw, "r", encoding="utf-8") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    return None
                value = json.load(stream)
            if (isinstance(value, dict) and value.get("id") == name[:-5]
                    and (isinstance(value.get("items"), list) or isinstance(value.get("notes"), list))):
                return projection(value) if self.shared else value
        except (OSError, ValueError):
            return None
        return None

    def sharing(self) -> dict:
        value = _read_json(self.settings_path)
        if not isinstance(value, dict):
            return {"known": False, "on": False}
        return {"known": True, "on": bool(value.get("on")), "at": value.get("at")}

    def set_sharing(self, on: bool) -> None:
        _write_json(self.settings_path, {"on": bool(on), "at": time.time()})

    def put(self, board: dict) -> bool:
        bid = str(board.get("id") or "")
        if not BOARD_ID.fullmatch(bid):
            return False
        from contextlib import ExitStack
        import secrets
        import stat
        with ExitStack() as stack:
            parent = self._directory(stack)
            name = f"{bid}.json"
            old = self._read(parent, name)

            try:
                mode = os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode
                if not stat.S_ISREG(mode) or old is None:
                    raise ValueError("Board destination must be an existing board regular file")
            except FileNotFoundError:
                pass
            if old is not None and "items" not in old and "items" in board:
                # Preserve the old chat mirror inode before replacing its directory entry.
                backup = f".legacy-{bid}-{secrets.token_hex(8)}.json"
                os.link(name, backup, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            temporary = ".board-" + secrets.token_hex(16)
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(board, stream, ensure_ascii=False)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
            finally:
                try:
                    os.unlink(temporary, dir_fd=parent)
                except FileNotFoundError:
                    pass
        return True

    def get(self, bid: str) -> dict | None:
        if not BOARD_ID.fullmatch(bid or ""):
            return None
        from contextlib import ExitStack
        with ExitStack() as stack:
            return self._read(self._directory(stack), f"{bid}.json")

    def all(self) -> list[dict]:
        from contextlib import ExitStack
        out = []
        with ExitStack() as stack:
            fd = self._directory(stack)
            for name in sorted(os.listdir(fd)):
                if not name.endswith(".json") or not BOARD_ID.fullmatch(name[:-5]):
                    continue
                value = self._read(fd, name)
                if isinstance(value, dict) and value.get("id") == name[:-5]:
                    out.append(value)
        out.sort(key=lambda b: -b["updatedAt"] if type(b.get("updatedAt")) in (int, float) else 0)
        return out

    def remove(self, bid: str) -> bool:
        if not BOARD_ID.fullmatch(bid or ""):
            return False
        from contextlib import ExitStack
        with ExitStack() as stack:
            fd = self._directory(stack)
            if self._read(fd, f"{bid}.json") is None:
                return False
            try:
                os.unlink(f"{bid}.json", dir_fd=fd)
                return True
            except FileNotFoundError:
                return False

    def prune(self, keep: list[str]) -> int:
        from contextlib import ExitStack
        if len(keep) > 1000 or any(not isinstance(b, str) or not BOARD_ID.fullmatch(b) for b in keep):
            raise ValueError("Prune requires at most 1000 valid board ids")
        wanted = set(keep)
        removed = 0
        with ExitStack() as stack:
            fd = self._directory(stack)
            for name in os.listdir(fd):
                if name.endswith(".json") and BOARD_ID.fullmatch(name[:-5]) and name[:-5] not in wanted:
                    value = self._read(fd, name)
                    # Historical mirrors are not canonical boards and are preserved.
                    if value is not None and "items" in value:
                        os.unlink(name, dir_fd=fd)
                        removed += 1
        return removed

    def find(self, ref: str) -> dict | None:
        """A board by id, else by name (case-insensitive, exact before a unique prefix)."""
        ref = str(ref or "").strip()
        if not ref:
            return None
        hit = self.get(ref) if BOARD_ID.fullmatch(ref) else None
        if hit:
            return hit
        boards = self.all()
        low = ref.lower()
        for board in boards:
            if str(board.get("name", "")).strip().lower() == low:
                return board
        starts = [b for b in boards if str(b.get("name", "")).strip().lower().startswith(low)]
        return starts[0] if len(starts) == 1 else None


class Inbox:
    """Entries the agent sent the page, one JSON file each."""

    def __init__(self, root: Path | None = None):
        self.dir = (root or data_dir()) / "inbox"
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.dir.chmod(0o700)

    def put(self, entry: dict) -> None:
        if not ENTRY_ID.fullmatch(str(entry.get("id", ""))):
            raise ValueError("Invalid inbox entry id")
        if len(json.dumps(entry, ensure_ascii=False).encode("utf-8")) > 64 * 1024:
            raise ValueError("Inbox entry exceeds 64 KiB")
        _write_json(self.dir / f"{entry['id']}.json", entry)
        for old in sorted(self.dir.glob("w*.json"), key=lambda p: p.stat().st_mtime)[:-_MAX_INBOX]:
            old.unlink(missing_ok=True)

    def list(self) -> list[dict]:
        out = []
        for path in sorted(self.dir.glob("w*.json"), key=lambda p: p.stat().st_mtime):
            value = _read_json(path)
            if isinstance(value, dict):
                out.append(value)
        return out

    def ack(self, entry_id: str) -> bool:
        if not ENTRY_ID.match(entry_id or ""):
            return False
        path = self.dir / f"{entry_id}.json"
        existed = path.exists()
        path.unlink(missing_ok=True)
        return existed


def _chat_id(value) -> str:
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value) else ""


class Links:
    """Which chat each board is linked to. The page owns the file and rewrites it whole."""

    def __init__(self, root: Path | None = None):
        self.path = (root or data_dir()) / "links.json"

    def set(self, links) -> int:
        if not isinstance(links, dict) or len(links) > 60:
            raise ValueError("Links require at most 60 entries")
        clean = {}
        for board, chat in (links.items() if isinstance(links, dict) else []):
            if BOARD_ID.fullmatch(str(board)) and _chat_id(chat):
                clean[str(board)] = chat
        _write_json(self.path, {"links": clean, "at": time.time()})
        return len(clean)

    def all(self) -> dict:
        value = _read_json(self.path)
        links = value.get("links") if isinstance(value, dict) else None
        return {b: c for b, c in links.items() if BOARD_ID.fullmatch(str(b)) and _chat_id(c)} if isinstance(links, dict) else {}

    def stamp(self) -> int:
        """Changes whenever the file does, so a reader can keep what it parsed."""
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return 0


class Follow:
    """What the hooks saw in linked chats, for the page to show and for the next turn to build on.

    - ``chats``: the latest turn of each linked chat, ``{state, at, turn, headline}``.
    - ``delivered``: per board, the time of the newest board change its chat has been told about.
    - ``told``: the boards each chat has been introduced to since its last compaction.
    - ``aliases``: the id a chat runs under after a compaction, pointing at the id the board knows.
    """

    def __init__(self, root: Path | None = None):
        self.path = (root or data_dir()) / "follow.json"

    def read(self) -> dict:
        value = _read_json(self.path)
        value = value if isinstance(value, dict) else {}
        return {key: value.get(key) if isinstance(value.get(key), dict) else {} for key in ("chats", "delivered", "told", "aliases")}

    def write(self, state: dict) -> None:
        chats = state.get("chats") or {}
        if len(chats) > _MAX_CHATS:
            keep = sorted(chats, key=lambda chat: -(chats[chat].get("at") or 0))[:_MAX_CHATS]
            state["chats"] = {chat: chats[chat] for chat in keep}
        aliases = state.get("aliases") or {}
        if len(aliases) > _MAX_ALIASES:
            state["aliases"] = dict(list(aliases.items())[-_MAX_ALIASES:])
        _write_json(self.path, state)

    def stamp(self) -> int:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return 0

    def for_page(self) -> dict:
        state = self.read()
        return {"chats": state["chats"], "delivered": state["delivered"]}
