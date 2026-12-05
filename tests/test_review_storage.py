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
