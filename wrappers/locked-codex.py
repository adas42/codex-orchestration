#!/usr/bin/python3
"""Launch the Codex CLI inside a fixed, fail-closed Bubblewrap sandbox.

Read-only mode:  codex [Codex arguments]
Worktree mode:   codex --worktree W --handoff H [--read-only PATH ...] [-- Codex arguments]
"""

import json
import os
import signal
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import sandbox_lib as sl  # noqa: E402

PROGRAM = 'locked-codex'
LAUNCHER = sl.LAUNCHER            # the CLI entry point to replace; None if the site has none
LAUNCHER_TEXT = '#!/bin/sh\nexec /usr/bin/python3 -I ' + str(sl.WRAPPERS / 'locked-codex.py') + ' "$@"\n'
VALUE_OPTIONS = ('--worktree', '--handoff', '--read-only')
FLAG_OPTIONS = ('--check', '--install-launcher', '--launcher-help')
USAGE = '''Usage: codex [Codex arguments]                      read-only mode (shell disabled)
       codex --worktree W --handoff H [--read-only PATH ...] [-- Codex arguments]
                                                    worktree mode (W writable, shell enabled)
       codex [--worktree W --handoff H ...] --check  check the sandbox; no model call
       codex --install-launcher                     install this launcher as bin/codex
       codex --launcher-help                        print this help
State is fixed at ''' + str(sl.WORKER_STATE) + '''; the caller's environment is not inherited.
'''

CHECK_COMMON = '''
import json, os, sys
p = json.loads(sys.argv[1])
readonly = lambda path: bool(os.statvfs(path).f_flag & os.ST_RDONLY)
assert not readonly(p['state']) and os.access(p['state'], os.W_OK), 'state is not writable'
assert all(readonly(path) for path in p['protected']), 'a protected state path is writable'
assert set(os.listdir(p['install'])) == set(p['install_visible']), 'extra installation paths exposed'
assert not os.path.exists(p['review_state']), 'reviewer state is visible'
assert not os.path.exists(p['home']), 'host home is visible'
assert os.listdir(p['task_logs']) == [], 'task logs are visible'
assert os.environ['CODEX_HOME'] == p['state'], 'unexpected state directory'
'''
CHECK_READONLY = CHECK_COMMON + '''
assert readonly(p['codes']), 'codes mount is writable'
print('PASS: read-only mode. codes read-only; state writable; protected config read-only;')
print('      reviewer state and host home hidden. No model request was made.')
'''
CHECK_WORKTREE = CHECK_COMMON + '''
assert not readonly(p['worktree']) and os.access(p['worktree'], os.W_OK), 'worktree is not writable'
assert not readonly(p['handoff']) and os.access(p['handoff'], os.W_OK), 'handoff is not writable'
assert readonly(p['common']), 'common Git metadata is writable'
assert all(readonly(path) for path in p['worktree_protected']), 'a protected worktree path is writable'
assert all(readonly(path) for path in p['extras']), 'a read-only extra is writable'
assert all(readonly(path) for path in p['conda']), 'a conda install is writable'
assert os.listdir(os.path.join(p['repo'], '.worktrees')) == [p['task']], 'other worktrees are visible'
visible = set(os.listdir(p['codes']))
assert visible <= set(p['allowed_top']), 'other code paths are visible: %s' % sorted(visible - set(p['allowed_top']))
run = open(os.path.join(p['state'], 'run', 'current.md')).read()
assert 'Repo rules file: %s\\n' % (p['rules_path'] or 'none') in run, 'run file names the wrong repo rules'
assert 'Handoff folder: %s\\n' % p['handoff'] in run, 'run file names the wrong handoff folder'
assert readonly(os.path.join(p['state'], 'run')), 'run file is writable'
assert p['rules_path'] is None or open(p['rules_path']).read(), 'repo rules file is unreadable'
print('PASS: worktree mode. worktree and handoff writable; Git metadata, protected files,')
print('      extras and conda read-only; other worktrees and repos hidden; repo rules: %s.'
      % ('readable' if p['rules_path'] else 'none for this repo'))
print('      No model request was made. Authentication and network are not tested.')
'''


def fail(message):
    raise sl.WrapperError(message)


def parse(args):
    """Launcher options first; Codex arguments after '--' (or alone, read-only mode)."""
    options = {'read_only': []}
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '--':
            return options, args[index + 1:]
        if arg in VALUE_OPTIONS:
            if index + 1 >= len(args) or not args[index + 1] or args[index + 1].startswith('-'):
                fail('provide %s with a nonempty path' % arg)
            if arg == '--read-only':
                options['read_only'].append(args[index + 1])
            elif arg in options:
                fail('provide %s once' % arg)
            else:
                options[arg] = args[index + 1]
            index += 2
        elif arg in FLAG_OPTIONS:
            if arg in options:
                fail('provide %s once' % arg)
            options[arg] = True
            index += 1
        elif index == 0:
            return options, args  # Plain Codex invocation: read-only mode.
        else:
            fail('put Codex arguments after --, e.g. codex --worktree W --handoff H -- --model X')
    return options, []


def validate(options, codex_args):
    for alone in ('--install-launcher', '--launcher-help'):
        if alone in options and (len(options) > 2 or options['read_only'] or codex_args):
            fail(alone + ' must be used alone')
    if '--check' in options and codex_args:
        fail('--check takes no Codex arguments')
    if '--handoff' in options and '--worktree' not in options:
        fail('--handoff requires --worktree')
    if options['read_only'] and '--worktree' not in options:
        fail('--read-only requires --worktree')
    if '--worktree' in options and '--handoff' not in options:
        fail('--worktree requires --handoff (the report needs a home)')


def install_launcher():
    if LAUNCHER is None:
        fail('site.json names no launcher to replace on this machine')
    for path in (LAUNCHER.parent, sl.WRAPPERS):
        sl.fixed_directory(path)
    backup = LAUNCHER.parent / (LAUNCHER.name + '.before-lockdown')
    staged = LAUNCHER.parent / (LAUNCHER.name + '.lockdown-staged')
    if backup.exists() or backup.is_symlink() or staged.exists() or staged.is_symlink():
        fail('Backup/staged launcher already exists; refusing to overwrite it')
    if not (LAUNCHER.exists() or LAUNCHER.is_symlink()):
        fail('Existing CLI entrypoint is missing; refusing to replace it')
    sl.native()
    with staged.open('x') as output:
        output.write(LAUNCHER_TEXT)
    staged.chmod(0o755)
    # Preserve the original launcher (including a symlink, without following it).
    LAUNCHER.rename(backup)
    try:
        staged.rename(LAUNCHER)
    except OSError:
        backup.rename(LAUNCHER)
        raise
    print('Installed locked entrypoint: ' + str(LAUNCHER))
    print('Original launcher retained: ' + str(backup))
    print('Run the locked entrypoint with --check before starting a session.')


def warn_launcher():
    if LAUNCHER is None:
        sl.say(PROGRAM, 'NOTE: site.json names no launcher; plain `codex` is not locked on this machine.')
        return
    try:
        current = LAUNCHER.read_text() if not LAUNCHER.is_symlink() else None
    except OSError:
        current = None
    if current != LAUNCHER_TEXT:
        sl.say(PROGRAM, 'WARNING: ' + str(LAUNCHER) + ' is not the locked launcher; plain `codex` '
               'runs unsandboxed. Run --install-launcher (re-check after package upgrades).')


def run_check(sandbox, target, protected):
    visible = {'state'} | {path.relative_to(sl.INSTALL).parts[0] for path in sl.CODEX_READ
                           if sl.under(path, sl.INSTALL)}
    payload = dict(state=str(sl.WORKER_STATE), protected=[str(path) for path in protected],
                   install=str(sl.INSTALL), install_visible=sorted(visible),
                   review_state=str(sl.REVIEW_STATE),
                   home=os.path.expanduser('~'), task_logs=str(sl.WORKER_STATE / 'task-logs'),
                   codes=str(sl.codes_root()))
    if target is None:
        script, workdir = CHECK_READONLY, sl.codes_root()
    else:
        codes = sl.codes_root()
        tops = {target.repo.relative_to(codes).parts[0], sl.HANDOFF_DIRNAME}
        tops.update(extra.relative_to(codes).parts[0] for extra in target.extras)
        payload.update(worktree=str(target.worktree), handoff=str(target.handoff),
                       common=str(target.common), repo=str(target.repo), task=target.worktree.name,
                       worktree_protected=[str(path) for path in sl.protected_worktree_paths(target.worktree)],
                       extras=[str(extra) for extra in target.extras],
                       conda=[str(root) for root in sl.CONDA_ROOTS if root.is_dir()],
                       allowed_top=sorted(tops),
                       rules_path=str(target.rules) if target.rules else None)
        script, workdir = CHECK_WORKTREE, target.worktree
    command = sandbox.command(workdir, [sl.PYTHON, '-I', '-c', script, json.dumps(payload)])
    return subprocess.call(command, env={}, stdin=subprocess.DEVNULL)


def main():
    try:
        options, codex_args = parse(sys.argv[1:])
        validate(options, codex_args)
        if '--launcher-help' in options:
            print(USAGE, end='')
            return 0
        if '--install-launcher' in options:
            install_launcher()
            return 0
        sl.require_runtime()
        sl.fixed_directory(sl.INSTALL)
        binary = sl.native()
        codes = sl.codes_root()
        protected = sl.prepare_state(sl.WORKER_STATE, hidden=('task-logs',))
        target = None
        if '--worktree' in options:
            target = sl.prepare_worker(options['--worktree'], options['--handoff'], options['read_only'])
            sl.write_run_file(sl.WORKER_STATE, target.rules, target.handoff)
        else:
            sl.write_run_file(sl.WORKER_STATE)
        sandbox = sl.worker_sandbox(target, protected)
        if '--check' in options:
            warn_launcher()
            return run_check(sandbox, target, protected)
        if target is None:
            # Read-only mode: shell execution stays disabled (user's instruction).
            cwd = os.path.realpath(os.getcwd())
            workdir = cwd if sl.under(sl.Path(cwd), codes) else codes
            command = sandbox.command(workdir, [binary, '--disable', 'shell_tool'] + codex_args)
            os.execve(command[0], command, {})
        before = sl.snapshot(target.worktree)
        argv = [binary] + sl.worker_codex_options(target) + ['--cd', target.worktree] + codex_args
        command = sandbox.command(target.worktree, argv)
        # Keep the post-run check alive if Ctrl-C reaches the launcher.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        status = subprocess.call(command, env={})
        changed = sl.changed_paths(before, sl.snapshot(target.worktree))
        if changed:
            sl.say(PROGRAM, 'PROTECTED PATH CHANGED in the worktree: ' + ', '.join(changed) +
                   '. Do not merge until the user has checked them.')
            return 3
        if not any(target.handoff.glob('report*.md')):
            sl.say(PROGRAM, 'NOTE: no report*.md in ' + str(target.handoff) +
                   '; ask Codex to write one before handing the worktree over.')
        return status if status >= 0 else 128 - status
    except (sl.WrapperError, OSError) as error:
        sl.say(PROGRAM, str(error))
        return 2


if __name__ == '__main__':
    sys.exit(main())
