"""Bounded, validated dashboard API for canonical profile-owned boards."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.routing import APIRoute

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _load(name: str, filename: str):
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / filename)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


def _store():
    return _load("hermes_whiteboard_store", "store.py")


def _picked():
    return _load("hermes_whiteboard_picked", "picked.py")


def _kanban():
    return _load("hermes_whiteboard_kanban", "kanban.py")


validation = _load("hermes_whiteboard_validation", "validation.py")


class BoundedRoute(APIRoute):
    """Consume every method's body before FastAPI or an endpoint can parse it."""
    def get_route_handler(self):
        handler = super().get_route_handler()
        limit = 64 * 1024
        if self.path.endswith("/boards/{board_id}") and "PUT" in self.methods:
            limit = 2 * 1024**2
        elif self.path.endswith("/picked-file/write"):
            limit = 8 * 1024**2

        async def bounded(request: Request):
            request.state.whiteboard_body = await validation.read_body(request, limit)
            return await handler(request)
        return bounded


router = APIRouter(route_class=BoundedRoute)


def _body(request):
    return validation.obj(request.state.whiteboard_body)


@router.get("/settings")
def get_settings() -> dict:
    return _store().settings()


@router.put("/settings")
def put_settings(request: Request) -> dict:
    value = validation.settings(_body(request))
    store = _store()
    try:
        return store.set_settings(value)
    except store.InvalidSettings as error:
        raise HTTPException(422, str(error)) from None


@router.post("/runs/context")
def run_context(request: Request) -> dict:
    body = _body(request)
    validation.identifier(body.get("profile"))
    validation.require(body["profile"].lower() != "default", "A dedicated profile is required")
    validation.identifier(body.get("board"))
    return _load("hermes_whiteboard_runs", "runs.py").run_context(body["profile"], body["board"])


@router.get("/inbox")
def inbox() -> dict:
    store = _store()
    return {"entries": store.Inbox().list(), "follow": store.Follow().for_page()}


@router.post("/links")
def links(request: Request) -> dict:
    return {"stored": _store().Links().set(validation.links(_body(request).get("links")))}


@router.post("/inbox/{entry_id}/ack")
def ack(entry_id: str) -> dict:
    import re
    validation.require(re.fullmatch(r"w[0-9a-f]{12}", entry_id) is not None, "Invalid inbox id")
    return {"removed": _store().Inbox().ack(entry_id)}


@router.get("/sharing")
def get_sharing() -> dict:
    return _store().Boards().sharing()


@router.post("/sharing")
def sharing(request: Request) -> dict:
    on = _body(request).get("on")
    validation.require(type(on) is bool, "Expected boolean")
    boards = _store().Boards()
    boards.set_sharing(on)
    return boards.sharing()


@router.get("/boards")
def get_boards() -> dict:
    return {"boards": _store().Boards().all()}


@router.get("/boards/{board_id}")
def get_board(board_id: str) -> dict:
    validation.identifier(board_id)
    value = _store().Boards().get(board_id)
    if value is None:
        raise HTTPException(404, "Board not found")
    return value


@router.put("/boards/{board_id}")
def put_board(board_id: str, request: Request) -> dict:
    value = validation.board(_body(request), board_id)
    return {"stored": _store().Boards().put(value)}


@router.delete("/boards/{board_id}")
def delete_board(board_id: str) -> dict:
    validation.identifier(board_id)
    return {"removed": _store().Boards().remove(board_id)}


@router.post("/boards/prune")
def prune(request: Request) -> dict:
    keep = validation.array(_body(request).get("keep"), 1000)
    for bid in keep:
        validation.identifier(bid)
    return {"removed": _store().Boards().prune(keep)}


@router.post("/picked-file/write")
def write_picked_file(request: Request) -> dict:
    body = _body(request)
    validation.text(body.get("path"), empty=False)
    validation.text(body.get("text"), 8 * 1024**2)
    store = _store()
    return _picked().write_text(body["path"], body["text"], store.hermes_home(), roots=store.settings()["exportRoots"])


@router.get("/kanban/boards")
def kanban_boards() -> dict:
    return _kanban().boards()


@router.post("/kanban/cards")
def kanban_cards(request: Request) -> dict:
    body = _body(request)
    cards = validation.cards(body)
    return _kanban().create_cards(body["board"], cards, start=body.get("start", False))


@router.get("/kanban/board/{slug}")
def kanban_board(slug: str) -> dict:
    validation.identifier(slug)
    return _kanban().read_board(slug)
