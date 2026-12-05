"""Mutation-focused witnesses where unrelated guards masked the intended boundary."""
from contextlib import ExitStack
import os
from pathlib import Path

import pytest
from test_tools import picked, store


def export_root(tmp_path):
    root = tmp_path / 'exports'
    root.mkdir()
    return root


def test_mutation_default_export(tmp_path):
    root = export_root(tmp_path)
    result = picked.write_text(str(root / 'out.md'), 'secret')
    assert not result['ok'], result
    assert not (root / 'out.md').exists()


def test_mutation_traversal(tmp_path):
    root = export_root(tmp_path)
    (root / 'nested').mkdir()
    result = picked.write_text(str(root / 'nested' / '..' / 'out.md'), 'secret', roots=[root])
    assert not result['ok'], result
    assert not (root / 'out.md').exists()


def test_mutation_export_size(tmp_path, monkeypatch):
    root = export_root(tmp_path)
    monkeypatch.setattr(picked, 'MAX_WRITE_BYTES', 3)
    result = picked.write_text(str(root / 'out.md'), 'four', roots=[root])
    assert not result['ok'], result
    assert not list(root.iterdir())


def test_mutation_owned_directory(tmp_path):
    import json
    root = export_root(tmp_path)
    unrelated = root / 'package.json'
    original = {'id': 'package', 'items': [], 'private': True}
    unrelated.write_text(json.dumps(original))
    store.set_settings({'boardStore': str(root), 'exportRoots': [], 'agentProfile': 'web-agent'})
    boards = store.Boards()
    assert boards.get('package') is None, 'project JSON must not become a board'
    assert not boards.remove('package')
    assert json.loads(unrelated.read_text()) == original


def test_mutation_board_shape(tmp_path):
    boards = store.Boards(tmp_path)
    assert boards.put({'id': 'b1', 'items': []})
    intruder = boards.dir / 'package.json'
    intruder.write_text('{"id":"package","private":true}')
    assert boards.get('package') is None
    assert not boards.remove('package')
    with pytest.raises(ValueError):
        boards.put({'id': 'package', 'items': []})
    assert intruder.read_text() == '{"id":"package","private":true}'


def test_mutation_system_alias_portable(tmp_path, monkeypatch):
    # Emulate only OS alias discovery; directory traversal still uses real fds.
    private = tmp_path / 'private'
    actual = private / 'var'
    actual.mkdir(parents=True)
    real_open, real_link, real_path = os.open, os.path.islink, os.path.realpath
    monkeypatch.setattr(picked.os.path, 'islink', lambda p: True if p == '/var' else real_link(p))
    monkeypatch.setattr(picked.os.path, 'realpath', lambda p: '/private/var' if p == '/var' else real_path(p))

    def mapped_open(path, flags, *args, **kwargs):
        if path == 'private':
            return real_open(private, flags)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(picked.os, 'open', mapped_open)
    with ExitStack() as stack:
        error = None
        fd = None
        try:
            fd = picked._directory(Path('/var'), stack)
        except OSError as exc:
            error = exc
        assert error is None and fd is not None, f'OS alias walk failed: {error}'
        expected, found = actual.stat(), os.fstat(fd)
        assert (found.st_dev, found.st_ino) == (expected.st_dev, expected.st_ino)


def test_mutation_system_alias():
    for alias in ('/var', '/tmp', '/etc'):
        if not os.path.islink(alias) or os.path.realpath(alias) != '/private' + alias:
            continue
        error = None
        with ExitStack() as stack:
            try:
                fd = picked._directory(Path(alias), stack)
            except OSError as exc:
                error = exc
            assert error is None, f'OS-owned alias must remain usable: {error}'
            expected = os.stat(alias)
            actual = os.fstat(fd)
            assert (actual.st_dev, actual.st_ino) == (expected.st_dev, expected.st_ino)
