"""Bounded JSON and explicit dashboard input shapes (no storage side effects)."""
import json
import math
import re

from fastapi import HTTPException

ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
SESSION = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
ORIGINS = {"person", "agent", "kanban", "suite", "result", "unknown"}
MAX_ITEMS = 600
BOARD_KEYS = {"id", "name", "items", "layout", "links", "proposals", "receipts", "createdAt", "updatedAt", "view", "chat", "changes", "sessions", "fromKanban"}
TEXT_KEYS = {"text", "title", "name", "body", "headline", "owner", "due", "error", "activity", "prompt", "summary"}


def require(condition, message="Invalid input"):
    if not condition:
        raise HTTPException(422, message)


def identifier(value, session=False):
    require(isinstance(value, str) and (SESSION if session else ID).fullmatch(value) is not None, "Invalid identifier")
    return value


def text(value, limit=4000, empty=True):
    require(isinstance(value, str) and len(value) <= limit and (empty or bool(value)), "Invalid text")
    return value


def obj(value):
    require(isinstance(value, dict), "Expected an object")
    return value


def array(value, limit):
    require(isinstance(value, list) and len(value) <= limit, "Invalid list")
    return value


def check_depth(raw, maximum=32):
    """Scan JSON tokens before invoking the recursive JSON decoder."""
    depth = 0
    quoted = escaped = False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            require(depth <= maximum, "JSON nesting exceeds limit")
        elif byte in (93, 125):
            depth -= 1


async def read_body(request, limit):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "Request body exceeds limit")
        data.extend(chunk)
    check_depth(data)
    if not data:
        return None
    try:
        value = json.loads(data, parse_constant=lambda value: require(False, "Non-finite JSON number"))
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(422, "Invalid JSON") from None
    return obj(value)


def number(value, path):
    require(type(value) in (int, float) and (not isinstance(value, float) or math.isfinite(value)), f"{path}: Expected a finite number")


def walk(value, key="", path=""):
    """Validate nested renderer metadata without discarding captured owner routes."""
    if isinstance(value, dict):
        for name, child in value.items():
            child_path = f"{path}.{name}" if path else name
            if name in {"createdAt", "updatedAt", "at", "timestamp", "startedAt", "finishedAt"}:
                number(child, child_path)
            if name in {"progress", "run", "chat", "view", "fromKanban"} and child is not None:
                require(isinstance(child, dict), f"{child_path}: Expected an object")
            if name in {"frame", "for"} and child is not None:
                require(isinstance(child, str) and ID.fullmatch(child) is not None, f"{child_path}: Invalid identifier")
            if name in {"x", "y", "w", "h", "width", "height", "zoom"}:
                number(child, child_path)
            if name in {"state", "model", "stamp", "label", "tone", "sticker", "by", "slug", "trace", "traceProfile", "color"} and child is not None:
                require(isinstance(child, str) and len(child) <= 4000, f"{child_path}: Expected text")
            if name in {"sources", "noteIds", "flags"}:
                require(isinstance(child, list) and len(child) <= 1000 and all(isinstance(entry, str) for entry in child), f"{child_path}: Expected a list of strings")
            if name in {"items", "points"}:
                require(isinstance(child, list) and len(child) <= (10000 if name == "points" else MAX_ITEMS), f"{child_path}: Invalid list")
                for index, entry in enumerate(child):
                    if name == "points":
                        require(isinstance(entry, list) and len(entry) == 2, f"{child_path}[{index}]: Expected a coordinate pair")
                        for axis, coordinate in enumerate(entry):
                            number(coordinate, f"{child_path}[{index}][{axis}]")
                    else:
                        require(isinstance(entry, dict), f"{child_path}[{index}]: Expected an object")
            if name == "kind" and key == "items":
                kinds = {"note", "frame", "waypoint", "hub", "text", "ink", "result", "sticker"}
                if not path.startswith("items["):
                    kinds |= {"group", "owner", "action"}
                require(isinstance(child, str) and child in kinds, f"{child_path}: Invalid item kind")
            if name in TEXT_KEYS and child is not None:
                text(child)
            if name in {"id", "noteId", "boardId"} and child is not None:
                identifier(child, session=(name == "id" and key == "chat"))
            if name in {"sessionId", "session_id", "runtimeId"} and child is not None:
                identifier(child, session=True)
            if name == "run" and child is not None:
                obj(child)
            if name == "route" and child is not None:
                require(isinstance(child, (dict, str)), "Invalid captured route")
                if isinstance(child, str):
                    identifier(child)
            if name == "profile" and child is not None:
                identifier(child)
            if name == "origin":
                obj(child)
                require(isinstance(child.get("kind"), str) and child["kind"] in ORIGINS, "Invalid origin")
                if "ref" in child:
                    text(child["ref"], 200)
            if name == "influences":
                require(isinstance(child, list) and all(isinstance(v, str) and v in ORIGINS for v in child), "Invalid influences")
            walk(child, name, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            walk(child, key, f"{path}[{index}]")
    elif isinstance(value, str):
        text(value)
    elif isinstance(value, float):
        require(math.isfinite(value), "Non-finite number")


def board(value, board_id):
    obj(value)
    identifier(board_id)
    require(value.get("id") == board_id, "Board id does not match path")
    clean = {key: child for key, child in value.items() if key in BOARD_KEYS}
    items = array(clean.get("items"), MAX_ITEMS)
    seen = set()
    for item in items:
        obj(item)
        item_id = identifier(item.get("id"))
        require(item_id not in seen, "Duplicate item id")
        seen.add(item_id)
        for field in ("x", "y", "w", "h", "width", "height"):
            if field in item:
                require(type(item[field]) in (int, float), "Invalid item geometry")
    for key, limit in (("links", 60), ("proposals", 600), ("receipts", 600), ("sessions", 1000), ("changes", 1000)):
        if key in clean:
            for entry in array(clean[key], limit):
                obj(entry)
    for link in clean.get("links", []):
        identifier(link.get("from"))
        identifier(link.get("to"))
    for key in ("view", "chat", "fromKanban"):
        if key in clean and clean[key] is not None:
            obj(clean[key])
    for key, value in (clean.get("view") or {}).items():
        if key in {"x", "y", "zoom"}:
            require(type(value) in (int, float), "Invalid view geometry")
    for run in clean.get("sessions", []):
        identifier(run.get("sessionId"), session=True)
    walk(clean)
    return clean


def settings(value):
    obj(value)
    clean = {"boardStore": value.get("boardStore", ""), "exportRoots": value.get("exportRoots", []), "agentProfile": value.get("agentProfile", "whiteboard-agent")}
    text(clean["boardStore"])
    for root in array(clean["exportRoots"], 60):
        text(root, empty=False)
    identifier(clean["agentProfile"])
    return clean


def links(value):
    value = obj(value)
    require(len(value) <= 60, "Too many links")
    for bid, sid in value.items():
        identifier(bid)
        identifier(sid, session=True)
    return value


def cards(value):
    identifier(value.get("board"))
    entries = array(value.get("cards"), 24)
    require(bool(entries), "No cards")
    for entry in entries:
        obj(entry)
        text(entry.get("title"), 120, empty=False)
        text(entry.get("body", ""))
        text(entry.get("key", ""), 100)
    if "start" in value:
        require(type(value["start"]) is bool, "Expected boolean")
    return entries
