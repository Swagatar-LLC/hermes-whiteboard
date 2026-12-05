"""Prove guardrail tests go red with each control removed, without editing the checkout.

Run with the same pytest interpreter used for the suite:
  uv run --no-project --with pytest python tests/security_mutations.py --output .local/reports/k4-mutations.log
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
    ('run-record', 'if (!updateSession(run.sessionId, run, board.id))', 'if ($board.get().id === board.id && !updateSession(run.sessionId, run, board.id))', 'switching boards during creation'),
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
    ('archive', "async function archiveRun(run) {\n  try {\n    await routeRequest(run.route, 'session.archive', { profile: run.profile, session_id: run.sessionId, archived: true })", 'async function archiveRun(run) {\n  try {', 'visible run records'),
]
PY_MUTATIONS = [
    ('run-profile-exists', 'runs.py', 'if not profile_exists(profile):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('run-board-id', 'runs.py', 'if not isinstance(board_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", board_id):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('run-path-boundary', 'runs.py', 'if not cwd.resolve().is_relative_to(home.resolve()):', 'if False:', 'test_run_folder_requires_existing_profile_and_valid_board'),
    ('sharing-origin', 'tools.py', '"notes": [_origin_data(n) for n in board.get("notes") or []]', '"notes": board.get("notes") or []', 'test_read_labels_and_quotes_nonperson_items'),
    ('follow-origin', 'follow.py', 'extra = f" [origin: {source}]"', 'extra = f""', 'test_follow_origin_label_and_quote'),
    ('follow-quote', 'follow.py', 'text = "> " + text', 'text = text', 'test_follow_origin_label_and_quote'),
]


def run(command, env=None, cwd=ROOT):
    result = subprocess.run(command, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    return result.returncode, result.stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    log = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    code, output = run(['node', '--test', *map(str, (ROOT / 'tests').glob('*.mjs'))])
    log.append('BASELINE JS\n' + output)
    if code: raise RuntimeError('Baseline JS is not green')
    code, output = run([sys.executable, '-m', 'pytest', 'tests', '-q'])
    log.append('BASELINE PYTHON\n' + output)
    if code: raise RuntimeError('Baseline Python is not green')
    source = JS.read_text()
    with tempfile.TemporaryDirectory(prefix='whiteboard-mutations-', dir=os.environ['TMPDIR']) as directory:
        scratch = Path(directory)
        for name, old, new, pattern in MUTATIONS:
            assert source.count(old) == 1, (name, source.count(old))
            path = scratch / 'plugin.mjs'
            path.write_text(source.replace(old, new))
            env = {**os.environ, 'WHITEBOARD_TEST_SOURCE': str(path)}
            code, output = run(['node', '--test', '--test-name-pattern', pattern, 'tests/board.test.mjs'], env=env)
            log.append(f'REMOVED {name}; exit={code}\n{output}')
            args.output.write_text('\n\n'.join(log))
            assert code != 0 and ('ERR_ASSERTION' in output or 'AssertionError' in output or 'Wrong ambient gateway' in output), f'Mutation survived or failed for the wrong reason: {name}\n{output}'
            print(f'RED {name}: exit {code}')
        copy = scratch / 'package'
        copy.mkdir()
        (copy / 'tests').mkdir()
        for path in ROOT.glob('*.py'): shutil.copy2(path, copy / path.name)
        for path in (ROOT / 'tests').glob('test_*.py'): shutil.copy2(path, copy / 'tests' / path.name)
        for name, filename, old, new, pattern in PY_MUTATIONS:
            path = copy / filename
            original = (ROOT / filename).read_text()
            assert original.count(old) == 1, name
            path.write_text(original.replace(old, new))
            code, output = run([sys.executable, '-m', 'pytest', 'tests', '-q', '-k', pattern], cwd=copy)
            path.write_text(original)
            log.append(f'REMOVED {name}; exit={code}\n{output}')
            assert code != 0 and 'AssertionError' in output, f'Mutation survived or failed for the wrong reason: {name}\n{output}'
            print(f'RED {name}: exit {code}')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text('\n\n'.join(log))
    print(f'VERIFIED: {len(MUTATIONS) + len(PY_MUTATIONS)} controls went red; original source untouched. Log: {args.output}')


if __name__ == '__main__':
    main()
