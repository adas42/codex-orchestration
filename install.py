#!/usr/bin/python3
"""Install the Codex orchestration for one machine.

    ./install.py site/<machine>.json                  show the plan; change nothing
    ./install.py site/<machine>.json --apply          copy new files; refuse changed ones
    ./install.py site/<machine>.json --apply --force  also replace changed files,
                                                      keeping each old one as <file>.bak-<time>
Never deletes anything.
"""

import json
from pathlib import Path
import shutil
import sys
import time

REPO = Path(__file__).resolve().parent
TEXT_SUFFIXES = {'.md', '.sh', '.py', '.json', ''}


def plan(site):
    install = Path(site['install'])
    wrappers = install / '.codex' / 'wrappers'
    skill_dir = Path(site['claude_config']) / 'skills' / 'orchestrate'
    values = {'{{WRAPPERS}}': str(wrappers), '{{SKILL_DIR}}': str(skill_dir),
              '{{REPO}}': str(REPO), '{{CODES}}': site['codes'], '{{INSTALL}}': str(install)}
    items = []  # (target, content bytes, executable)

    def add(source, target, template=False):
        data = source.read_bytes()
        if template:
            text = data.decode()
            for key, value in values.items():
                text = text.replace(key, value)
            data = text.encode()
        items.append((target, data, source.stat().st_mode & 0o111 != 0))

    for name in ('sandbox_lib.py', 'review-support.py', 'task-support.py', 'locked-codex.py',
                 'codex-review', 'codex-task', 'testsupport.py', 'test_codex_review.py',
                 'test_codex_task.py'):
        add(REPO / 'wrappers' / name, wrappers / name)
    items.append((wrappers / 'site.json', (json.dumps(site, indent=2) + '\n').encode(), False))
    add(REPO / 'docs' / 'WRAPPERS.md', wrappers / 'README.md')
    add(REPO / 'docs' / 'LOCKDOWN.md', wrappers / 'LOCKDOWN.md')
    for role, state in (('worker', install / 'state'), ('reviewer', install / '.codex')):
        add(REPO / 'rules' / role / 'AGENTS.md', state / 'AGENTS.md')
        for source in sorted((REPO / 'rules' / role / 'repo-rules').glob('*.md')):
            add(source, state / 'repo-rules' / source.name)
    for source in sorted((REPO / 'skill' / 'orchestrate').rglob('*')):
        if source.is_file():
            add(source, skill_dir / source.relative_to(REPO / 'skill' / 'orchestrate'),
                template=source.suffix in TEXT_SUFFIXES)
    for name, directory in site['rule_targets'].items():
        add(REPO / 'claude-rules' / name, Path(directory) / name)
    state_dirs = [install / 'state', install / '.codex']
    return items, state_dirs, Path(site['codes']) / '.agent-handoff'


def status(target, data):
    if not target.exists() and not target.is_symlink():
        return 'new'
    if target.is_symlink() or not target.is_file():
        return 'CHANGED'
    return 'same' if target.read_bytes() == data else 'CHANGED'


def main(argv):
    if not argv or argv[0].startswith('-') or any(a not in ('--apply', '--force') for a in argv[1:]):
        print(__doc__.strip())
        return 2
    apply, force = '--apply' in argv, '--force' in argv
    if force and not apply:
        print('--force needs --apply')
        return 2
    site = json.loads(Path(argv[0]).read_text())
    items, state_dirs, handoff_root = plan(site)
    counts = {'new': 0, 'same': 0, 'CHANGED': 0}
    for target, data, _ in items:
        state = status(target, data)
        counts[state] += 1
        if state != 'same':
            print('%-8s %s' % (state, target))
    print('Plan for %s: %d new, %d same, %d changed.' % (site['name'], counts['new'], counts['same'], counts['CHANGED']))
    if counts['CHANGED']:
        print('Compare a changed file with: diff -u <installed file> <repo file>')
    if not apply:
        print('Nothing changed. Re-run with --apply (and --force to replace changed files).')
        return 0
    if counts['CHANGED'] and not force:
        print('Refusing: changed files need --force (old versions are kept as .bak-<time>).')
        return 1
    stamp = time.strftime('%Y%m%d-%H%M%S')
    for directory in state_dirs:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    handoff_root.mkdir(parents=True, exist_ok=True)
    for target, data, executable in items:
        state = status(target, data)
        if state == 'same':
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if state == 'CHANGED':
            backup = target.with_name(target.name + '.bak-' + stamp)
            shutil.move(str(target), str(backup))
            print('kept     %s' % backup)
        target.write_bytes(data)
        target.chmod(0o755 if executable else 0o644)
        print('wrote    %s' % target)
    do_the_least = Path(site['rule_targets'].get('do-the-least.md', '')) / 'do-the-least.md'
    print('Done. Check that %s/CLAUDE.md has the line "@rules/do-the-least.md" (installed at %s).'
          % (site['claude_config'], do_the_least))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
