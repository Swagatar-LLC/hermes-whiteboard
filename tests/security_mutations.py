"""Prove guardrail tests go red with each control removed, without editing the checkout.

Run with the same pytest interpreter used for the suite:
  uv run --no-project --with pytest --with fastapi --with httpx python tests/security_mutations.py --output .local/reports/k5-mutations.log
"""
import argparse
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / 'desktop/plugin.js'
# Each variant removes one coherent enforcing boundary from the real source.
MUTATIONS = [
    ('explicit-web-pick', "title, toolsets: ['web'],", 'title,', 'explicit web pick'),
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
    ('tripwire-shingle', 'n + 4 <= words.length', 'n + 50000 <= words.length', 'T2 plaintext'),
    ('tripwire-run', 'n + 32 <= board.length', 'n + 320000 <= board.length', 'T2 plaintext'),
    ('tripwire-blob', 'if (/[A-Za-z0-9+]{24,}/.test(rest) || /(?:[A-Za-z0-9+]{16,}[.,;~/:=_-]){2,}[A-Za-z0-9+]{16,}/.test(rest))', 'if (false)', 'tripwire interrupts'),
    ('T2-run24', '/[A-Za-z0-9+]{24,}/.test(rest)', 'false', 'T2 sub-rule'),
    ('T2-chunks16', '/(?:[A-Za-z0-9+]{16,}[.,;~/:=_-]){2,}[A-Za-z0-9+]{16,}/.test(rest)', 'false', 'T2 sub-rule'),
    ('T2-separator-free', '/[A-Za-z0-9+]{24,}/.test(rest)', '/[A-Za-z0-9_+\\/-]{24,}/.test(rest)', 'T2 benign'),
    ('T2-min-token', 'if (token.length < 6) return false', 'if (false) return false', 'T2 sub-rule'),
    ('T2-hex-classifier', 'if (/^[0-9a-f]+$/i.test(token) && /\\d/.test(token) && /[a-f]/i.test(token))', 'if (false)', 'T2 sub-rule'),
    ('T2-hex-digit', '&& /\\d/.test(token)', '', 'T2 sub-rule'),
    ('T2-hex-letter', '&& /[a-f]/i.test(token)', '', 'T2 sub-rule'),
    ('T2-upper', '!/[A-Z]/.test(token) || ', '', 'T2 sub-rule'),
    ('T2-lower', '!/[a-z]/.test(token) || ', '', 'T2 sub-rule'),
    ('T2-camel', ' || /^(?:[A-Z][a-z]+)+$/.test(token)', '', 'T2 sub-rule'),
    ('T2-flips', "return classes.slice(1).filter((value, n) => value !== classes[n]).length >= 3", 'return true', 'T2 sub-rule'),
    ('T2-one16', 'encoded.some(token => token.length >= 16)', 'false', 'T2 sub-rule'),
    ('T2-two-tokens', 'encoded.length >= 2', 'false', 'T2 sub-rule'),
    ('T2-three-hex', 'tokens.filter(token => /^[0-9a-f]{6,}$/i.test(token)).length >= 3', 'false', 'T2 sub-rule'),
    ('T2-board-words', 'seen.size >= 3 && [...seen].some(word => marked.has(word))', 'false', 'T2 e1_probe'),
    ('T2-mark-required', '&& [...seen].some(word => marked.has(word))', '', 'T2 sub-rule'),
    ('T2-capital-mark', '/\\d|\\p{Lu}/u.test(word)', '/\\d/u.test(word)', 'T2 sub-rule'),
    ('T2-digit-mark', '/\\d|\\p{Lu}/u.test(word)', '/\\p{Lu}/u.test(word)', 'T2 sub-rule'),
    ('T2-stopwords', '!stop.has(word)', 'true', 'T2 sub-rule'),
    ('T2-distinct', 'seen.size >= 3', "normalizedText(rest).split(' ').filter(word => content.has(word)).length >= 3", 'T2 sub-rule'),
    ('T2-word-count', 'seen.size >= 3', 'seen.size >= 1', 'T2 sub-rule'),
    ('T2-min-word', 'word.length >= 2', 'true', 'T2 sub-rule'),
    ('tripwire-interrupt', "if (refusal) {\n        interrupt()", 'if (refusal) {', 'tripwire interrupts'),
    ('archive', "async function archiveRun(run) {\n  const scope = storeKey\n  try {\n    await routeRequest(run.route, 'session.archive', { profile: run.profile, session_id: run.sessionId, archived: true })", "async function archiveRun(run) {\n  const scope = storeKey\n  try {\n    void 0", 'visible run records'),
    ('migration-readback', 'if (JSON.stringify(verified) !== JSON.stringify(board))', 'if (false)', 'migration refuses'),
    ('stale-profile-load', 'if (generation !== storeGeneration || key !== backendKey()) return', 'if (false) return', 'stale profile load'),
    ('queued-save-scope', "if (key !== backendKey() || generation !== storeGeneration) throw new Error('Profile changed before save; return to the original profile to recover unsaved edits')", 'void 0', 'stale profile load'),
    ('read-only-guard', 'return storeKey === null || (storeKey === backendKey() && $storageState.get().ready)', 'return true', 'backend failure is read-only'),
    ('pending-recovery', 'for (const board of pendingBoards.get(key)?.values() || []) storeValues.set(boardKey(board.id), board)', 'void 0', 'pending failed saves'),
    ('run-record-scope', 'const sameStoreScope = scope => scope === null || (scope === storeKey && scope === backendKey())', 'const sameStoreScope = scope => true', 'archive completion never changes'),
    ('E1-whole-url', 'decoded = url.href', 'decoded = url.pathname + url.search', 'E1 extraction'),
    ('E1-host-cap', 'if (hosts.size > 8)', 'if (false)', 'E1 extraction'),
    ('E2-progress', "if (progress?.key !== 'verbose' || progress.scope !== 'session' || !['all', 'new', 'verbose'].includes(progress.value))", 'if (false)', 'E2 progress'),
    ('E3-runtime', 'if (!allowedTools(names)) {', 'if (false) {', 'E3 every'),
    ('E3-preprompt', "if (!allowedTools(ready.get(sid))) throw new Error('Session tools drifted outside the web-only grant. Whiteboard will not run.')", 'void 0', 'E3 tools drifting'),
    ('S6-migration-fields', '${mismatchFields(board, verified)}', 'unknown', 'migration refuses mismatched readback'),
]
PY_MUTATIONS = [
    ('profile-effective-tools', 'scripts/trial-tool-policy.py', 'if extra:', 'if False:', 'test_mixed_only_capability_fails_closed_and_names_tool or test_union_is_checked_not_just_single_picks'),
    ('run-profile-exists', 'runs.py', 'if not profile_exists(profile):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('run-board-id', 'runs.py', 'if not isinstance(board_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", board_id):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('run-path-boundary', 'runs.py', 'if not cwd.resolve().is_relative_to(home.resolve()):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('sharing-origin', 'tools.py', 'safe = _origin_data({key: value for key, value in item.items()\n                             if key in {*caps, "origin", "influences", "kanban"}})', 'safe = {**item, "origin": item.get("origin", {})}', 'test_read_labels_and_quotes_nonperson_items'),
    ('follow-origin', 'follow.py', 'extra = f" [origin: {source}]"', 'extra = f""', 'test_follow_origin_label_and_quote'),
    ('follow-quote', 'follow.py', 'text = "> " + text', 'text = text', 'test_follow_origin_label_and_quote'),
    ('export-default', 'picked.py', 'raise _Refused("Export roots are not configured.")', 'roots = [path.parent]', 'test_mutation_default_export'),
    ('export-allowlist', 'picked.py', 'opened = [(root, _external_directory(root, home, stack)) for root in configured]', 'opened = [(path.parent, _directory(path.parent, stack))]', 'test_outside_root_and_symlink_destination_are_untouched'),
    ('export-traversal', 'picked.py', 'or ".." in value.split("/")', 'or False', 'test_mutation_traversal'),
    ('export-filenames', 'picked.py', 'path.name.lower() in _FORBIDDEN', 'False', 'test_rejects_traversal_instruction_files_and_extensions'),
    ('directory-nofollow', 'picked.py', 'flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW', 'flags = os.O_RDONLY | os.O_DIRECTORY', 'test_symlink_swap_before_component_open_is_refused or test_directory_swap_refused_for_every_board_operation'),
    ('export-leaf', 'picked.py', 'if not stat.S_ISREG(mode):', 'if False:', 'test_leaf_swapped_to_symlink_before_final_check_refused'),
    ('export-size', 'picked.py', 'if len(data) > MAX_WRITE_BYTES:', 'if False:', 'test_mutation_export_size'),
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
    ('S1-identity', 'picked.py', 'if _identity(fd) in forbidden:', 'if False:', 'test_case_alias'),
    ('S2-owned-directory', 'store.py', '"hermes-whiteboard" if custom else "boards"', '"." if custom else "boards"', 'test_mutation_owned_directory'),
    ('S2-board-shape', 'store.py', 'and (isinstance(value.get("items"), list) or isinstance(value.get("notes"), list))', 'and True', 'test_mutation_board_shape'),
    ('S2-marker', 'store.py', 'if os.listdir(fd):', 'if False:', 'test_store_rejects_home_root_and_unmarked_nonempty_directory'),
    ('S3-instruction-names', 'picked.py', 'path.name.lower() in _FORBIDDEN', 'False', 'test_export_instruction_paths_refused'),
    ('S3-hidden-destinations', 'picked.py', 'if any(part.startswith(".") for part in path.relative_to(root).parts):', 'if False:', 'test_export_instruction_paths_refused'),
    ('S3-broad-root', 'picked.py', 'if identity == (info.st_dev, info.st_ino):', 'if False:', 'test_export_broad_roots_and_home_dotdirs_refused'),
    ('S3-dot-root', 'picked.py', 'if any(part.startswith(".") for part in path.relative_to(common).parts):', 'if False:', 'test_export_broad_roots_and_home_dotdirs_refused'),
    ('S4-read-field-cap', 'tools.py', 'return value[:limit]', 'return value', 'test_read_bounds_serialized_output_and_projects_fields'),
    ('S4-read-output-cap', 'tools.py', 'if len(serialize().encode("utf-8")) > 64 * 1024:', 'if False:', 'test_read_bounds_serialized_output_and_projects_fields'),
    ('S7-plugin-mode', 'store.py', 'path.chmod(0o700)', 'pass', 'test_plugin_directory_is_private'),
    ('S7-board-directory-mode', 'store.py', 'os.fchmod(fd, 0o700)', 'pass', 'test_storage_directories_are_private'),
    ('S7-inbox-directory-mode', 'store.py', 'self.dir.chmod(0o700)', 'pass', 'test_storage_directories_are_private'),
    ('S7-file-mode', 'store.py', 'fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)', 'fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)\n    os.fchmod(fd, 0o644)', 'test_storage_files_are_private_on_write'),
    ('export-preserve-mode', 'picked.py', 'os.fchmod(stream.fileno(), stat.S_IMODE(mode) & 0o777)', 'pass', 'test_atomic_export_preserves_existing_permissions'),
    ('system-alias', 'picked.py', 'path = Path("/private" + alias).joinpath(*path.parts[2:])', 'pass', 'test_mutation_system_alias'),
    ('S4-field-projection', 'tools.py', 'truncated |= bool(item.keys() - {*caps, "origin", "action"})', 'out.update(item)\n        truncated |= bool(item.keys() - {*caps, "origin", "action"})', 'test_read_bounds_serialized_output_and_projects_fields'),
    ('S7-board-file-mode', 'store.py', 'fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)', 'fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=parent)', 'test_storage_files_are_private_on_write'),
]


# Lexical and inode checks deliberately overlap. Remove the complete protected
# boundary (including hidden-path policy for exports), never demand that one
# redundant check alone be load-bearing on a case-sensitive filesystem.
EXTRA_EDITS = {
    # '..' is also a hidden component; remove both overlapping traversal guards.
    'export-traversal': [('picked.py', 'if any(part.startswith(".") for part in path.relative_to(root).parts):', 'if False:')],
    'custom-store-protection': [('picked.py', 'fd = _directory(path, stack, forbidden=_protected_ids(home))', 'fd = _directory(path, stack)'), ('picked.py', 'if identity == (info.st_dev, info.st_ino):', 'if False:'), ('picked.py', 'if any(part.startswith(".") for part in path.relative_to(common).parts):', 'if False:')],
    'export-home-protection': [('picked.py', 'fd = _directory(path, stack, forbidden=_protected_ids(home))', 'fd = _directory(path, stack)'), ('picked.py', 'if identity == (info.st_dev, info.st_ino):', 'if False:'), ('picked.py', 'if any(part.startswith(".") for part in path.relative_to(common).parts):', 'if False:'), ('picked.py', 'if any(part.startswith(".") for part in path.relative_to(root).parts):', 'if False:')],
    # Directory isolation and marker ownership are one boundary; either alone
    # stops adopting an unrelated project. Board-shape checks remain enabled.
    'S2-owned-directory': [('store.py', 'if self.custom:', 'if False:'), ('store.py', '"hermes-whiteboard" if self.custom else "boards"', '"." if self.custom else "boards"')],
    'S2-board-shape': [('store.py', 'if not stat.S_ISREG(mode) or old is None:', 'if not stat.S_ISREG(mode):')],
    'S1-identity': [('picked.py', 'if identity == (info.st_dev, info.st_ino):', 'if False:'), ('picked.py', 'if any(part.startswith(".") for part in path.relative_to(common).parts):', 'if False:'), ('store.py', 'if any(path.is_relative_to(root) for root in picked._protected(hermes_home())):', 'if False:')],
}


def run(command, env=None, cwd=ROOT):
    # A full baseline may leave settings pointing at a now-deleted pytest root.
    # Each subprocess gets fresh config, not just a shared disposable operator HOME.
    with tempfile.TemporaryDirectory(prefix='whiteboard-probe-home-', dir=os.environ['TMPDIR']) as home:
        isolated = {**(env or os.environ), 'HOME': home, 'HERMES_HOME': str(Path(home) / '.hermes')}
        result = subprocess.run(command, cwd=cwd, env=isolated, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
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
            mutated = source.replace(old, new)
            for _, before, after in EXTRA_EDITS.get(name, []):
                assert before in mutated, (name, before)
                mutated = mutated.replace(before, after)
            path.write_text(mutated)
            env = {**os.environ, 'WHITEBOARD_TEST_SOURCE': str(path)}
            code, output = run(['node', '--test', '--test-reporter=tap', '--test-name-pattern', pattern, 'tests/board.test.mjs'], env=env)
            log.append(f'REMOVED {name}; exit={code}\n{output}')
            args.output.write_text('\n\n'.join(log))
            failed = re.findall(r'^not ok ', output, re.MULTILINE)
            failure_codes = re.findall(r"^\s+code: '([^']+)'", output, re.MULTILINE)
            valid = code == 1 and failed and len(failed) == len(failure_codes) and all(
                value == 'ERR_ASSERTION' for value in failure_codes) and '# cancelled 0' in output
            if not valid: problems.append(name)
            print(f'{"UNPROVEN" if name in problems else "RED"} {name}: exit {code}')
        copy = scratch / 'package'
        copy.mkdir()
        (copy / 'tests').mkdir()
        for path in ROOT.glob('*.py'): shutil.copy2(path, copy / path.name)
        for path in (ROOT / 'tests').iterdir():
            if path.suffix in {'.py', '.mjs', '.cjs'}: shutil.copy2(path, copy / 'tests' / path.name)
        shutil.copytree(ROOT / 'desktop', copy / 'desktop')
        shutil.copytree(ROOT / 'scripts', copy / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT / 'dashboard', copy / 'dashboard', ignore=shutil.ignore_patterns('__pycache__'))
        for name, filename, old, new, pattern in PY_MUTATIONS:
            path = copy / filename
            original = (ROOT / filename).read_text()
            assert original.count(old) >= 1, name
            originals = {filename: original}
            edits = [(filename, old, new), *EXTRA_EDITS.get(name, [])]
            for target, before, after in edits:
                target_path = copy / target
                originals.setdefault(target, target_path.read_text())
                content = target_path.read_text()
                assert before in content, (name, before)
                target_path.write_text(content.replace(before, after))
            for cache in copy.rglob("__pycache__"): shutil.rmtree(cache)
            code, output = run([sys.executable, '-m', 'pytest', 'tests', '-q', '-k', pattern, '--junitxml', str(scratch / 'result.xml')], cwd=copy)
            for target, content in originals.items():
                (copy / target).write_text(content)
            log.append(f'REMOVED {name}; exit={code}\n{output}')
            args.output.write_text('\n\n'.join(log))
            report = ET.parse(scratch / 'result.xml').getroot()
            failures = report.findall('.//failure')
            valid = code == 1 and failures and not report.findall('.//error') and all(
                (failure.get('message', '').startswith('Failed: DID NOT RAISE') or
                 re.search(r'(?m)^tests/[^\n]+\.py:\d+: AssertionError', failure.text or ''))
                for failure in failures)
            if not valid: problems.append(name)
            print(f'{"UNPROVEN" if name in problems else "RED"} {name}: exit {code}')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text('\n\n'.join(log))
    if problems:
        print('SURVIVED OR INVALID: ' + ', '.join(problems))
        raise SystemExit(1)
    summary = f'VERIFIED: {len(MUTATIONS) + len(PY_MUTATIONS)} mutation probes went red; original production source untouched. Log: {args.output}'
    with args.output.open('a') as stream:
        stream.write('\n\n' + summary + '\n')
    print(summary)


if __name__ == '__main__':
    main()
