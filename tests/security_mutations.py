"""Prove guardrail tests go red with each control removed, without editing the checkout.

Run with the same pytest interpreter used for the suite:
  uv run --no-project --with pytest --with fastapi --with httpx python tests/security_mutations.py --output .local/reports/k5-mutations.log
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / 'desktop/plugin.js'
# Each variant removes one enforcing decision from the real source.
MUTATIONS = [
    ('tier-zero', "if (role === 'planning')", 'if (false)', 'tier zero:'),
    ('ask-tier', "role: 'planning',\n      text: askPrompt", "role: 'agent',\n      text: askPrompt", 'tier zero:'),
    ('profile', 'sessionParams({ profile, title,', "sessionParams({ profile: 'default', title,", 'missing dedicated profile'),
    ('visible', 'sessionParams({ profile, title,', 'sessionParams({ hidden: true, profile, title,', 'visible run records'),
    ('tool-preflight', "if (!allowedTools(names) || shown.total !== names.length)", 'if (false)', 'unexpected or unverifiable tools'),
    ('assembled-tools', 'if (!allowedTools(assembled))', 'if (false)', 'assembled tools must'),
    ('owner-route', 'const request = created.request', 'const request = host.request', 'session RPCs remain'),
    ('run-record', 'if (!updateSession(run.sessionId, run, board.id, scope))', 'if ($board.get().id === board.id && !updateSession(run.sessionId, run, board.id, scope))', 'switching boards during creation'),
    ('origin-immutable', 'origin: itemOrigin(previous.get(item.id) || ', 'origin: itemOrigin(', 'edits preserve origins'),
    ('legacy-origin', "item?.kanban ? 'kanban' : 'unknown'", "item?.kanban ? 'kanban' : 'person'", 'edits preserve origins'),
    ('ingress-origin', "return { items: items.map(item => ({ ...item, origin: { kind: 'agent' } })), links }", 'return { items, links }', 'creation sites set their own origins'),
    ('owner-influence', "replace(item.noteId, { owner: item.owner, influences: [...(lookup.get(item.noteId)?.influences || []), 'agent'] })", 'replace(item.noteId, { owner: item.owner })', 'agent-supplied owner metadata'),
    ('hand-consent', 'if (!extra.confirmed && !confirmOrigins(board, Boolean(extra.context)))', 'if (false)', 'hand and route refuse'),
    ('route-consent', 'if (!confirmOrigins(start, true)) return false', 'if (false) return false', 'hand and route refuse'),
    ('per-stop-cap', '.slice(0, 600))', '.slice(0, 60000))', 'prior results are'),
    ('total-cap', "while (entries.join('\\n').length > 1800)", "while (entries.join('\\n').length > 180000)", 'prior results are'),
    ('delimiter', ".replaceAll('<', '‹').replaceAll('>', '›').slice(0, 600)", '.slice(0, 600)', 'prior results are'),
    ('tripwire-tool', "if (!WEB_TOOLS.has(name)) return `Stopped: unexpected tool ${name || '(missing name)'}.`", "if (!WEB_TOOLS.has(name)) return ''", 'tripwire interrupts'),
    ('tripwire-args', "return 'Stopped: web_extract URL arguments are unavailable.'", "return ''", 'tripwire interrupts'),
    ('tripwire-shingle', 'n + 5 <= words.length', 'n + 50000 <= words.length', 'tripwire interrupts'),
    ('tripwire-run', 'n + 32 <= board.length', 'n + 320000 <= board.length', 'tripwire interrupts'),
    ('tripwire-blob', 'if (/[A-Za-z0-9_+\\/-]{64,}/.test(decoded))', 'if (false)', 'tripwire interrupts'),
    ('tripwire-interrupt', "if (refusal) {\n        interrupt()", 'if (refusal) {', 'tripwire interrupts'),
    ('archive', "async function archiveRun(run) {\n  const scope = storeKey\n  try {\n    await routeRequest(run.route, 'session.archive', { profile: run.profile, session_id: run.sessionId, archived: true })", "async function archiveRun(run) {\n  const scope = storeKey\n  try {\n    void 0", 'visible run records'),
    ('migration-readback', 'if (JSON.stringify(verified) !== JSON.stringify(board))', 'if (false)', 'migration refuses'),
    ('stale-profile-load', 'if (generation !== storeGeneration || key !== backendKey()) return', 'if (false) return', 'stale profile load'),
    ('queued-save-scope', "if (key !== backendKey() || generation !== storeGeneration) throw new Error('Profile changed before save; return to the original profile to recover unsaved edits')", 'void 0', 'stale profile load'),
    ('read-only-guard', 'return storeKey === null || (storeKey === backendKey() && $storageState.get().ready)', 'return true', 'backend failure is read-only'),
    ('pending-recovery', 'for (const board of pendingBoards.get(key)?.values() || []) storeValues.set(boardKey(board.id), board)', 'void 0', 'pending failed saves'),
    ('run-record-scope', 'const sameStoreScope = scope => scope === null || (scope === storeKey && scope === backendKey())', 'const sameStoreScope = scope => true', 'archive completion never changes'),
]
PY_MUTATIONS = [
    ('run-profile-exists', 'runs.py', 'if not profile_exists(profile):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('run-board-id', 'runs.py', 'if not isinstance(board_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", board_id):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('run-path-boundary', 'runs.py', 'if not cwd.resolve().is_relative_to(home.resolve()):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('sharing-origin', 'tools.py', '"notes": [_origin_data(n) for n in board.get("notes") or []]', '"notes": board.get("notes") or []', 'test_read_labels_and_quotes_nonperson_items'),
    ('follow-origin', 'follow.py', 'extra = f" [origin: {source}]"', 'extra = f""', 'test_follow_origin_label_and_quote'),
    ('follow-quote', 'follow.py', 'text = "> " + text', 'text = text', 'test_follow_origin_label_and_quote'),
    ('export-default', 'picked.py', 'raise _Refused("Export roots are not configured.")', 'roots = [path.parent]', 'test_exports_disabled_by_default'),
    ('export-allowlist', 'picked.py', 'opened = [(root, _directory(root, stack)) for root in configured]', 'opened = [(path.parent, _directory(path.parent, stack))]', 'test_outside_root_and_symlink_destination_are_untouched'),
    ('export-traversal', 'picked.py', 'or ".." in value.split("/")', 'or False', 'test_rejects_traversal_instruction_files_and_extensions'),
    ('export-filenames', 'picked.py', 'path.name.lower() in _FORBIDDEN', 'False', 'test_rejects_traversal_instruction_files_and_extensions'),
    ('directory-nofollow', 'picked.py', 'flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW', 'flags = os.O_RDONLY | os.O_DIRECTORY', 'test_symlink_swap_before_component_open_is_refused or test_directory_swap_refused_for_every_board_operation'),
    ('export-leaf', 'picked.py', 'if mode is not None and not stat.S_ISREG(mode):', 'if False:', 'test_leaf_swapped_to_symlink_before_final_check_refused'),
    ('export-size', 'picked.py', 'if len(data) > MAX_WRITE_BYTES:', 'if False:', 'test_invalid_text_size_and_missing_parent_leave_no_tempfiles'),
    ('export-atomic', 'picked.py', 'os.replace(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent)', 'fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600, dir_fd=parent)\n                os.write(fd, data)\n                os.close(fd)', 'test_hardlinked_destination_is_replaced_not_written_through'),
    ('stream-cap', 'validation.py', 'if len(data) + len(chunk) > limit:', 'if False:', 'test_streaming_limits_before_parsing'),
    ('predecode-depth', 'validation.py', '    check_depth(data)', '    pass', 'test_depth_scanner_handles_escaped_delimiters_before_decode'),
    ('board-item-count', 'validation.py', 'MAX_ITEMS = 600', 'MAX_ITEMS = 6000', 'test_valid_items_over_limit_are_refused'),
    ('board-text', 'validation.py', 'len(value) <= limit', 'True', 'test_invalid_board_shapes'),
    ('board-id', 'validation.py', '(SESSION if session else ID).fullmatch(value) is not None', 'True', 'test_invalid_board_shapes'),
    ('board-timestamps', 'validation.py', 'number(child, child_path)', 'pass', 'test_nested_nonfinite_and_boolean_timestamps'),
    ('board-metadata', 'validation.py', 'if name in {"progress", "run", "chat", "view", "fromKanban"} and child is not None:', 'if False:', 'test_invalid_renderer_data_has_useful_path'),
    ('links-count', 'validation.py', 'require(len(value) <= 60, "Too many links")', 'pass', 'test_count_guards_before_storage'),
    ('session-regex', 'validation.py', 'SESSION = re.compile(r"[A-Za-z0-9_.:-]{1,128}")', 'SESSION = re.compile(r".*")', 'test_invalid_board_shapes'),
    ('prune-count', 'validation.py', 'len(value) <= limit', '(limit == 1000 or len(value) <= limit)', 'test_count_guards_before_storage'),
    ('inbox-id', 'store.py', 'if not ENTRY_ID.fullmatch(str(entry.get("id", ""))):', 'if False:', 'test_legacy_preserved_and_inbox_limits'),
    ('inbox-size', 'store.py', 'if len(json.dumps(entry, ensure_ascii=False).encode("utf-8")) > 64 * 1024:', 'if False:', 'test_legacy_preserved_and_inbox_limits'),
    ('inbox-count', 'store.py', '_MAX_INBOX = 50', '_MAX_INBOX = 500', 'test_legacy_preserved_and_inbox_limits'),
    ('sharing-retention', 'store.py', '_write_json(self.settings_path, {"on": bool(on), "at": time.time()})', '_write_json(self.settings_path, {"on": bool(on), "at": time.time()})\n        if not on: self.prune([])', 'test_canonical_chat_projection_and_retention'),
    ('profile-storage', 'store.py', 'home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")', 'home = Path.home() / ".hermes"', 'test_default_store_isolation'),
    ('custom-store-protection', 'store.py', 'if any(path.is_relative_to(root) for root in picked._protected(hermes_home())):', 'if False:', 'test_settings_protect_hermes_root_directly'),
    ('custom-store-nonempty', 'store.py', 'if value.get("boardStore", "") != current["boardStore"] and Boards().all():', 'if False:', 'test_profiles_settings_and_custom_store'),
    ('legacy-mirror-backup', 'store.py', 'os.link(name, backup, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)', 'pass', 'test_legacy_preserved_and_inbox_limits'),
    ('export-home-protection', 'picked.py', 'if any(candidate.is_relative_to(root) for root in protected):', 'if False:', 'test_protects_default_home_and_supplied_profile_parent'),
]


def run(command, env=None, cwd=ROOT):
    result = subprocess.run(command, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    return result.returncode, result.stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    log = []
    problems = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Isolate baseline storage from the operator's real home.
    if not os.environ.get('TMPDIR'):
        raise RuntimeError('Set TMPDIR to a disposable scratch directory')
    home = tempfile.TemporaryDirectory(prefix='whiteboard-mutation-home-', dir=os.environ['TMPDIR'])
    os.environ['HOME'] = home.name
    os.environ['HERMES_HOME'] = str(Path(home.name) / '.hermes')
    code, output = run(['node', '--test', *map(str, (ROOT / 'tests').glob('*.mjs'))])
    log.append('BASELINE JS\n' + output)
    args.output.write_text('\n\n'.join(log))
    js_baseline = code
    code, output = run([sys.executable, '-m', 'pytest', 'tests', '-q'])
    log.append('BASELINE PYTHON\n' + output)
    args.output.write_text('\n\n'.join(log))
    if code or js_baseline: raise RuntimeError('Baseline suite is not green; see durable log')
    source = JS.read_text()
    with tempfile.TemporaryDirectory(prefix='whiteboard-mutations-', dir=os.environ['TMPDIR']) as directory:
        scratch = Path(directory)
        for name, old, new, pattern in MUTATIONS:
            assert source.count(old) == (3 if name == 'stale-profile-load' else 1), (name, source.count(old))
            path = scratch / 'plugin.mjs'
            path.write_text(source.replace(old, new))
            env = {**os.environ, 'WHITEBOARD_TEST_SOURCE': str(path)}
            code, output = run(['node', '--test', '--test-name-pattern', pattern, 'tests/board.test.mjs'], env=env)
            log.append(f'REMOVED {name}; exit={code}\n{output}')
            args.output.write_text('\n\n'.join(log))
            if not (code == 1 and ('ERR_ASSERTION' in output or 'AssertionError' in output or 'Wrong ambient gateway' in output) and 'SyntaxError' not in output): problems.append(name)
            print(f'{"UNPROVEN" if name in problems else "RED"} {name}: exit {code}')
        copy = scratch / 'package'
        copy.mkdir()
        (copy / 'tests').mkdir()
        for path in ROOT.glob('*.py'): shutil.copy2(path, copy / path.name)
        for path in (ROOT / 'tests').iterdir():
            if path.suffix in {'.py', '.mjs', '.cjs'}: shutil.copy2(path, copy / 'tests' / path.name)
        shutil.copytree(ROOT / 'desktop', copy / 'desktop')
        shutil.copytree(ROOT / 'dashboard', copy / 'dashboard', ignore=shutil.ignore_patterns('__pycache__'))
        for name, filename, old, new, pattern in PY_MUTATIONS:
            path = copy / filename
            original = (ROOT / filename).read_text()
            assert original.count(old) >= 1, name
            path.write_text(original.replace(old, new))
            for cache in copy.rglob("__pycache__"): shutil.rmtree(cache)
            code, output = run([sys.executable, '-m', 'pytest', 'tests', '-q', '-k', pattern], cwd=copy)
            path.write_text(original)
            log.append(f'REMOVED {name}; exit={code}\n{output}')
            args.output.write_text('\n\n'.join(log))
            if not (code == 1 and ('AssertionError' in output or 'Failed: DID NOT RAISE' in output) and 'SyntaxError' not in output and 'ImportError' not in output): problems.append(name)
            print(f'{"UNPROVEN" if name in problems else "RED"} {name}: exit {code}')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text('\n\n'.join(log))
    if problems:
        print('SURVIVED OR INVALID: ' + ', '.join(problems))
        raise SystemExit(1)
    print(f'VERIFIED: {len(MUTATIONS) + len(PY_MUTATIONS)} controls went red; original source untouched. Log: {args.output}')


if __name__ == '__main__':
    main()
