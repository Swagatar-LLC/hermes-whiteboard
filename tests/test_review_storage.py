"""Review regressions against disposable homes and real descriptor I/O."""
import json
import os
from pathlib import Path

import pytest
from test_tools import store, picked


@pytest.fixture
def home(tmp_path, monkeypatch):
    user = tmp_path / 'user'
    user.mkdir()
    monkeypatch.setenv('HOME', str(user))
    hermes = user / '.hermes'
    hermes.mkdir()
    monkeypatch.setenv('HERMES_HOME', str(hermes))
    return hermes


def test_case_alias_cannot_configure_protected_storage(home):
    alias = home.with_name('.HERMES')
    # Exercise native case alias on case-insensitive filesystems; same identity
    # still must be refused on case-sensitive hosts.
    if not alias.exists():
        alias = home
    for key in ('boardStore', 'exportRoots'):
        value = {'boardStore': '', 'exportRoots': [], 'agentProfile': 'web-agent'}
        value[key] = str(alias) if key == 'boardStore' else [str(alias)]
        with pytest.raises(ValueError):
            store.set_settings(value)


def test_case_alias_stale_config_cannot_read_protected_files(home):
    alias = home.with_name('.HERMES')
    if not alias.exists():
        alias = home
    (home / 'auth.json').write_text(json.dumps({'secret': 'sentinel'}))
    load, save = store._config()
    save({'plugins': {'entries': {'whiteboard': {'settings': {'boardStore': str(alias)}}}}})
    with pytest.raises(ValueError):
        store.Boards().get('auth')
    assert json.loads((home / 'auth.json').read_text()) == {'secret': 'sentinel'}


def test_custom_store_uses_owned_subdirectory(home, tmp_path):
    base = tmp_path / 'project'
    base.mkdir()
    package = base / 'package.json'
    package.write_text('{"private":true}')
    store.set_settings({'boardStore': str(base), 'exportRoots': [], 'agentProfile': 'web-agent'})
    boards = store.Boards()
    assert boards.get('package') is None
    assert not boards.remove('package')
    assert package.read_text() == '{"private":true}'
    assert boards.put({'id': 'b1', 'items': []})
    assert boards.dir == base / 'hermes-whiteboard'
    assert (boards.dir / '.whiteboard-store').read_text() == 'hermes-whiteboard:1\n'
    intruder = boards.dir / 'package.json'
    intruder.write_text('{"private":true}')
    assert boards.get('package') is None
    assert not boards.remove('package')
    with pytest.raises(ValueError):
        boards.put({'id': 'package', 'items': []})
    assert intruder.read_text() == '{"private":true}'


def test_store_rejects_home_root_and_unmarked_nonempty_directory(home, tmp_path):
    for base in (Path.home(), Path('/')):
        with pytest.raises(ValueError):
            store.set_settings({'boardStore': str(base), 'exportRoots': [], 'agentProfile': 'web-agent'})
    base = tmp_path / 'project'
    owned = base / 'hermes-whiteboard'
    owned.mkdir(parents=True)
    (owned / 'unrelated.json').write_text('{}')
    store.set_settings({'boardStore': str(base), 'exportRoots': [], 'agentProfile': 'web-agent'})
    with pytest.raises(ValueError):
        store.Boards().all()
