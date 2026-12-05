"""Policy regression cases; host integration: python tests/trial_host_probe.py."""
import importlib.util
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "scripts/trial-tool-policy.py"
spec = importlib.util.spec_from_file_location("trial_policy", PATH)
assert spec is not None and spec.loader is not None
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def inventory(extra=None):
    groups = {"web": policy.WEB, "search": {"web_search"}, "terminal": {"terminal"},
              "safe": policy.WEB | {"terminal"}, "empty": set()}
    groups.update(extra or {})

    def select(picks, disabled, quiet):
        enabled = set().union(*(groups[name] for name in picks))
        return enabled - set().union(*(groups[name] for name in disabled))

    return sorted(groups), groups.__getitem__, select


def test_disjoint_policy_preserves_web_and_contains_aggregates():
    assert policy.verify(*inventory()) == ["empty", "terminal"]


def test_mixed_only_capability_fails_closed_and_names_tool():
    with pytest.raises(RuntimeError, match="hidden_write"):
        policy.verify(*inventory({"mixed": policy.WEB | {"hidden_write"}}))


def test_union_is_checked_not_just_single_picks():
    names, resolve, select = inventory()

    def union_leak(picks, disabled, quiet):
        return select(picks, disabled, quiet) | ({"union_write"} if picks == names else set())

    with pytest.raises(RuntimeError, match="union_write"):
        policy.verify(names, resolve, union_leak)


def test_full_denylist_and_config_drift_are_refused():
    names, resolve, select = inventory()
    for wrong in [[], [name for name in names if name != "web"]]:
        with pytest.raises(RuntimeError, match="disjoint policy"):
            policy.verify(names, resolve, select, wrong)


def test_empty_or_extra_web_pick_refused():
    for tools in [set(), policy.WEB | {"extra"}]:
        with pytest.raises(RuntimeError, match="Web pick must yield exactly"):
            policy.verify(*inventory({"web": tools}))
