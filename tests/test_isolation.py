"""Every test must be safe even when its caller inherits the live profile."""
import os
from pathlib import Path


def test_default_fixture_isolates_hermes_home(tmp_path):
    home = Path(os.environ['HERMES_HOME'])
    assert home.is_relative_to(tmp_path)
    assert home == Path.home() / '.hermes'
