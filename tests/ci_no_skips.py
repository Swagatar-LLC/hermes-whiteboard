"""Explicit CI plugin: collection and runtime skips must never make CI green."""
import pytest


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter and reporter.stats.get("skipped"):
        reporter.write_sep("=", "CI forbids skipped tests")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
