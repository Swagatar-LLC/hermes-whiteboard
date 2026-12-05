"""Export containment checks; all filesystem state is disposable."""
import importlib.util
import os
import pytest
from pathlib import Path

spec = importlib.util.spec_from_file_location("export_under_test", Path(__file__).resolve().parents[1] / "picked.py")
assert spec is not None and spec.loader is not None
picked = importlib.util.module_from_spec(spec)
spec.loader.exec_module(picked)


def test_exports_disabled_by_default(tmp_path):
    target = tmp_path / "out.md"
    assert not picked.write_text(str(target), "secret")["ok"]
    assert not target.exists()


def test_overwrite_is_atomic_and_supports_nested_unicode(tmp_path):
    root = tmp_path / "exports"
    parent = root / "nested"
    parent.mkdir(parents=True)
    target = parent / "notes.MD"
    target.write_text("old")
    old_inode = target.stat().st_ino
    result = picked.write_text(str(target), "héllo", roots=[str(root)])
    assert result == {"ok": True, "path": str(target), "bytes": len("héllo".encode())}
    assert target.read_text() == "héllo"
    assert target.stat().st_ino != old_inode
    assert list(parent.iterdir()) == [target]
    assert picked.write_text(str(parent / "table.csv"), "a,b", roots=[root])["ok"]


@pytest.mark.parametrize("name", ["../escape.md", "nested/../escape.md", "AGENTS.md", "cLaUdE.Md", "SOUL.md", "GEMINI.md", ".cursorrules", "out.json"])
def test_rejects_traversal_instruction_files_and_extensions(tmp_path, name):
    root = tmp_path / "exports"
    root.mkdir()
    assert not picked.write_text(str(root / name), "bad", roots=[root])["ok"]
    assert list(root.iterdir()) == []
    assert not (tmp_path / "escape.md").exists()


@pytest.mark.parametrize("kind", ["relative", "missing", "file", "symlink", "ancestor_symlink"])
def test_roots_must_be_existing_absolute_non_symlink_directories(tmp_path, kind):
    actual = tmp_path / "actual"
    actual.mkdir()
    if kind == "relative":
        root = Path("relative")
    elif kind == "missing":
        root = tmp_path / "missing"
    elif kind == "file":
        root = tmp_path / "file"
        root.write_text("untouched")
    else:
        link = tmp_path / "link"
        link.symlink_to(actual, target_is_directory=True)
        root = link if kind == "symlink" else link / "nested"
        (actual / "nested").mkdir()
    assert not picked.write_text(str(root / "out.md"), "bad", roots=[root])["ok"]
    assert not list(actual.rglob("*.md"))


def test_protects_default_home_and_supplied_profile_parent(tmp_path, monkeypatch):
    monkeypatch.setattr(picked.Path, "home", lambda: tmp_path / "user")
    default = tmp_path / "user" / ".hermes"
    custom = tmp_path / "custom"
    profile = custom / "profiles" / "test"
    for root in (default, profile, custom / "sibling"):
        root.mkdir(parents=True)
        assert not picked.write_text(str(root / "out.md"), "bad", home=profile, roots=[root])["ok"]
        assert not (root / "out.md").exists()
    # An allowed ancestor must not permit a protected descendant either.
    assert not picked.write_text(str(default / "out.md"), "bad", home=profile, roots=[tmp_path])["ok"]


def test_outside_root_and_symlink_destination_are_untouched(tmp_path):
    root = tmp_path / "exports"
    root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("sentinel")
    leaf = root / "out.md"
    leaf.symlink_to(outside)
    assert not picked.write_text(str(outside), "bad", roots=[root])["ok"]
    assert not picked.write_text(str(leaf), "bad", roots=[root])["ok"]
    assert outside.read_text() == "sentinel"
    assert leaf.is_symlink()
    assert list(root.iterdir()) == [leaf]


@pytest.mark.parametrize("component", ["ancestor", "root", "parent"])
def test_symlink_swap_before_component_open_is_refused(tmp_path, monkeypatch, component):
    ancestor = tmp_path / "ancestor"
    root = ancestor / "exports"
    parent = root / "nested"
    parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    (outside / "exports" / "nested").mkdir(parents=True)
    (outside / "nested").mkdir()
    victim = {"ancestor": ancestor, "root": root, "parent": parent}[component]
    real_open = os.open
    swapped = False

    def swap(path, flags, *args, **kwargs):
        nonlocal swapped
        if path == victim.name and not swapped:
            swapped = True
            victim.rename(victim.with_name(victim.name + "-saved"))
            victim.symlink_to(outside, target_is_directory=True)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(picked.os, "open", swap)
    assert not picked.write_text(str(parent / "out.md"), "bad", roots=[root])["ok"]
    assert swapped
    assert not list(outside.rglob("*.md"))


def test_parent_symlink_swap_after_fd_acquired_cannot_redirect_write(tmp_path, monkeypatch):
    root = tmp_path / "exports"
    parent = root / "nested"
    parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    saved = root / "saved"
    real_open = os.open
    swapped = False

    def swap(path, flags, *args, **kwargs):
        nonlocal swapped
        if str(path).startswith(".whiteboard-") and not swapped:
            swapped = True
            parent.rename(saved)
            parent.symlink_to(outside, target_is_directory=True)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(picked.os, "open", swap)
    assert picked.write_text(str(parent / "out.md"), "safe", roots=[root])["ok"]
    assert swapped
    assert (saved / "out.md").read_text() == "safe"
    assert list(outside.iterdir()) == []


def test_leaf_swapped_to_symlink_before_final_check_refused(tmp_path, monkeypatch):
    root = tmp_path / "exports"
    root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("sentinel")
    leaf = root / "out.md"
    real_stat = os.stat
    swapped = False

    def swap(path, *args, **kwargs):
        nonlocal swapped
        if path == "out.md" and kwargs.get("dir_fd") is not None and not swapped:
            swapped = True
            leaf.symlink_to(outside)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(picked.os, "stat", swap)
    assert not picked.write_text(str(leaf), "bad", roots=[root])["ok"]
    assert swapped
    assert outside.read_text() == "sentinel"
    assert list(root.iterdir()) == [leaf]


def test_invalid_text_size_and_missing_parent_leave_no_tempfiles(tmp_path, monkeypatch):
    monkeypatch.setattr(picked, "MAX_WRITE_BYTES", 3)
    target = tmp_path / "out.md"
    for text in (None, "four", "éé"):
        assert not picked.write_text(str(target), text, roots=[tmp_path])["ok"]
    assert not picked.write_text(str(tmp_path / "missing" / "out.md"), "ok", roots=[tmp_path])["ok"]
    assert list(tmp_path.iterdir()) == []


def test_hardlinked_destination_is_replaced_not_written_through(tmp_path):
    root = tmp_path / "exports"
    root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("sentinel")
    leaf = root / "out.md"
    os.link(outside, leaf)
    assert picked.write_text(str(leaf), "new", roots=[root])["ok"]
    assert leaf.read_text() == "new"
    assert outside.read_text() == "sentinel"


def test_symlink_inserted_after_leaf_check_is_replaced_never_followed(tmp_path, monkeypatch):
    root = tmp_path / "exports"
    root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("sentinel")
    leaf = root / "out.md"
    real_replace = os.replace

    def swap(src, dst, **kwargs):
        leaf.symlink_to(outside)
        return real_replace(src, dst, **kwargs)

    monkeypatch.setattr(picked.os, "replace", swap)
    assert picked.write_text(str(leaf), "safe", roots=[root])["ok"]
    assert not leaf.is_symlink()
    assert leaf.read_text() == "safe"
    assert outside.read_text() == "sentinel"


def test_rename_failure_cleans_temporary_and_preserves_destination(tmp_path, monkeypatch):
    leaf = tmp_path / "out.md"
    leaf.write_text("old")

    def fail(*args, **kwargs):
        raise OSError("injected rename failure")

    monkeypatch.setattr(picked.os, "replace", fail)
    assert not picked.write_text(str(leaf), "new", roots=[tmp_path])["ok"]
    assert leaf.read_text() == "old"
    assert list(tmp_path.iterdir()) == [leaf]
