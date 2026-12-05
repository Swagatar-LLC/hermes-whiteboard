"""Configured, atomic Markdown/CSV exports using descriptor-relative I/O.

Directory descriptors prevent symlink swaps from redirecting writes. This is not a
sandbox against an OS principal able to rename an already-open directory outside
its root: such a principal can relocate the inode while we hold it. Configured
roots and their ancestors must not be renameable by hostile local principals.
Authenticated callers can change the allowlist (ADR 0001 §5 accepted residual).
"""
from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import stat

WRITE_SUFFIXES = (".md", ".csv")
MAX_WRITE_BYTES = 8 * 1024 * 1024
_FORBIDDEN = {"agents.md", "claude.md", "soul.md", ".cursorrules", "gemini.md", "hermes.md", "skill.md", "copilot-instructions.md"}


class _Refused(ValueError):
    pass


def _protected(home: Path | None) -> list[Path]:
    paths = [Path.home() / ".hermes"]
    if home is not None:
        supplied = Path(home).absolute()
        paths.append(supplied)
        if supplied.parent.name == "profiles":
            paths.append(supplied.parent.parent)
    return list({p for path in paths for p in (path, path.resolve())})


def _path(raw) -> Path:
    if not isinstance(raw, (str, os.PathLike)):
        raise _Refused("An absolute path is required.")
    value = os.fspath(raw)
    if not isinstance(value, str) or not value or "\x00" in value or ".." in value.split("/"):
        raise _Refused("Invalid export path.")
    path = Path(value)
    if not path.is_absolute():
        raise _Refused("An absolute path is required.")
    return path


def _identity(fd):
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


def _protected_ids(home):
    ids = set()
    for root in _protected(home):
        try:
            info = root.stat()
            ids.add((info.st_dev, info.st_ino))
        except FileNotFoundError:
            pass
    return ids


def _directory(path: Path, stack: ExitStack, start=None, parts=None, forbidden=()):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if start is None and parts is None and len(path.parts) > 1:
        alias = "/" + path.parts[1]
        # macOS owns these fixed aliases; all user-controlled components stay no-follow.
        if alias in {"/var", "/tmp", "/etc"} and os.path.islink(alias) and os.path.realpath(alias) == "/private" + alias:
            path = Path("/private" + alias).joinpath(*path.parts[2:])
    fd = os.open("/", flags) if start is None else start
    if start is None:
        stack.callback(os.close, fd)
    for part in path.parts[1:] if parts is None else parts:
        fd = os.open(part, flags, dir_fd=fd)
        stack.callback(os.close, fd)
        if _identity(fd) in forbidden:
            raise _Refused("Custom storage and exports must be outside Hermes home")
    return fd


def _external_directory(path, home, stack):
    # Shared ancestors of HOME are infrastructure, not export destinations.
    common = Path(os.path.commonpath([path, Path.home()]))
    if any(part.startswith(".") for part in path.relative_to(common).parts):
        raise _Refused("Custom roots cannot be inside dot-directories")
    fd = _directory(path, stack, forbidden=_protected_ids(home))
    identity = _identity(fd)
    # Reject aliases of broad roots and ancestors of protected state too.
    for root in [Path.home(), *_protected(home)]:
        for ancestor in (root, *root.parents):
            try:
                info = ancestor.stat()
            except FileNotFoundError:
                continue
            if identity == (info.st_dev, info.st_ino):
                raise _Refused("Custom roots must be narrow and outside Hermes home")
    return fd


def write_text(raw, text, home: Path | None = None, roots=None) -> dict:
    """Refuse by default; never follow directory or destination symlinks."""
    try:
        path = _path(raw)
        if path.name.lower() in _FORBIDDEN or path.suffix.lower() not in WRITE_SUFFIXES:
            raise _Refused("Only non-instruction .md and .csv files may be exported.")
        if not isinstance(text, str):
            raise _Refused("There was nothing to write.")
        data = text.encode("utf-8", errors="replace")
        if len(data) > MAX_WRITE_BYTES:
            raise _Refused("That export is too large to write.")
        if not isinstance(roots, (list, tuple)) or not roots:
            raise _Refused("Export roots are not configured.")
        protected = _protected(home)
        configured = [_path(root) for root in roots]
        for candidate in [path, *configured]:
            if any(candidate.is_relative_to(root) for root in protected):
                raise _Refused("Whiteboard never exports inside the Hermes home folder.")
        with ExitStack() as stack:
            forbidden = _protected_ids(home)
            opened = [(root, _external_directory(root, home, stack)) for root in configured]
            matches = [(root, fd) for root, fd in opened if path != root and path.is_relative_to(root)]
            if not matches:
                raise _Refused("The export must be inside a configured root.")
            root, root_fd = max(matches, key=lambda item: len(item[0].parts))
            if any(part.startswith(".") for part in path.relative_to(root).parts):
                raise _Refused("Exports cannot target dot-directories or hidden files")
            parent = _directory(path.parent, stack, root_fd, path.relative_to(root).parts[:-1], forbidden=forbidden)
            temporary = ".whiteboard-" + secrets.token_hex(16) + ".tmp"
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    try:
                        mode = os.stat(path.name, dir_fd=parent, follow_symlinks=False).st_mode
                    except FileNotFoundError:
                        mode = None
                    if mode is not None:
                        if not stat.S_ISREG(mode):
                            raise _Refused("The export destination must be a regular file, not a symlink.")
                        os.fchmod(stream.fileno(), stat.S_IMODE(mode) & 0o777)
                    os.fsync(stream.fileno())
                os.replace(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            finally:
                try:
                    os.unlink(temporary, dir_fd=parent)
                except FileNotFoundError:
                    pass
    except (_Refused, OSError, ValueError, TypeError) as error:
        return {"ok": False, "error": str(error)}
    return {"ok": True, "path": os.fspath(raw), "bytes": len(data)}
