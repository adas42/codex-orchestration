#!/usr/bin/python3
"""codex-task: run one orchestrated Codex task in a sandboxed linked worktree."""

import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import sandbox_lib as sl  # noqa: E402

PROGRAM = 'codex-task'
USAGE = '''Usage: codex-task --worktree WORKTREE --handoff DIR --prompt-file FILE
                  [--read-only PATH ...] [--timeout SECONDS]

  --worktree PATH     Linked worktree at codes/<repo>/.worktrees/<task> (writable)
  --handoff DIR       Task folder codes/.agent-handoff/<repo>-<task> (writable)
  --prompt-file FILE  prompt.md or prompt-N.md inside the handoff folder;
                      the report goes to report.md or report-N.md next to it
  --read-only PATH    Extra path under codes/ visible read-only (repeatable)
  --timeout SECONDS   Positive integer, maximum 9999999 (default 1800)
  --help              Print this help

Codex edits files only; it cannot commit. Exit: 0 completed; 2 invalid
arguments or preflight; 3 protected path changed or no report; 124 timeout;
128+N signal N; otherwise Codex's own failure status.
'''
SINGLE = {'--worktree': 'worktree', '--handoff': 'handoff', '--prompt-file': 'prompt',
          '--timeout': 'timeout'}


def parse(argv):
    if not argv or argv == ['']:
        print(USAGE, end='')
        sys.exit(0)
    if argv[0] in ('--help', '-h'):
        if len(argv) != 1:
            raise sl.WrapperError('--help takes no arguments')
        print(USAGE, end='')
        sys.exit(0)
    options = {'read_only': []}
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg not in SINGLE and arg != '--read-only':
            raise sl.WrapperError('unsupported argument: ' + arg)
        if index + 1 >= len(argv) or not argv[index + 1] or argv[index + 1].startswith('-'):
            raise sl.WrapperError('provide %s with a nonempty value' % arg)
        value = argv[index + 1]
        index += 2
        if arg == '--read-only':
            options['read_only'].append(value)
            continue
        key = SINGLE[arg]
        if key in options:
            raise sl.WrapperError('provide %s once' % arg)
        options[key] = value
    for key, flag in (('worktree', '--worktree'), ('handoff', '--handoff'), ('prompt', '--prompt-file')):
        if key not in options:
            raise sl.WrapperError(flag + ' is required (see --help)')
    timeout = options.get('timeout', '1800')
    if not re.fullmatch(r'[1-9][0-9]{0,6}', timeout):
        raise sl.WrapperError('provide --timeout once with positive integer seconds (maximum 9999999)')
    options['timeout'] = int(timeout)
    return options


def prompt_and_report(value, handoff):
    prompt = sl.real_path(value, 'Prompt file', directory=False)
    if prompt.parent != handoff:
        raise sl.WrapperError('Prompt file must be inside the handoff folder: ' + str(handoff))
    match = re.fullmatch(r'prompt(?:-([2-9]|[1-9][0-9]+))?\.md', prompt.name)
    if not match:
        raise sl.WrapperError('Prompt file must be named prompt.md or prompt-N.md (N >= 2)')
    report = handoff / ('report.md' if not match.group(1) else 'report-%s.md' % match.group(1))
    if os.path.lexists(str(report)):
        raise sl.WrapperError('Report already exists; refusing to overwrite: ' + str(report))
    return prompt, report


def git_summary(target):
    try:
        status = sl.preflight_git(target.worktree, 'status', '--short', '--untracked-files=all')
        stat = sl.preflight_git(target.worktree, 'diff', '--stat')
    except sl.WrapperError as error:
        return 'Could not read worktree state: ' + str(error) + '\n'
    return ('git status --short:\n' + (status or '(clean)\n') +
            'git diff --stat:\n' + (stat or '(no tracked changes)\n'))


def main():
    try:
        options = parse(sys.argv[1:])
        sl.require_runtime()
        target = sl.prepare_worker(options['worktree'], options['handoff'], options['read_only'])
        prompt, report = prompt_and_report(options['prompt'], target.handoff)
        text = prompt.read_text(encoding='utf-8')
        protected = sl.prepare_state(sl.WORKER_STATE, hidden=('task-logs',))
        sl.write_run_file(sl.WORKER_STATE, target.rules, target.handoff)
        before = sl.snapshot(target.worktree)
        argv = [sl.native()] + sl.worker_codex_options(target) + [
            '--ask-for-approval', 'never', 'exec', '--cd', target.worktree,
            '--output-last-message', report, '-']
        command = sl.worker_sandbox(target, protected).command(target.worktree, argv)
    except (sl.WrapperError, OSError, UnicodeDecodeError) as error:
        sl.say(PROGRAM, str(error))
        return 2

    supervisor = sl.Supervisor()
    supervisor.install()
    fd, log_path = sl.open_log(sl.WORKER_STATE / 'task-logs', 'task-')
    with os.fdopen(fd, 'wb') as log:
        def say(message):
            sl.say(PROGRAM, message, log)

        try:
            say('Worktree: ' + str(target.worktree))
            say('Handoff: ' + str(target.handoff))
            say('Prompt: ' + prompt.name + '; report: ' + report.name)
            for extra in target.extras:
                say('Read-only extra: ' + str(extra))
            say('Repo rules: ' + (str(target.rules) if target.rules else '(none for this repo)') +
                '; run file: ' + str(sl.WORKER_STATE / sl.RUN_FILE))
            say('Starting task; timeout: %s seconds.' % options['timeout'])
            say('Output log: ' + log_path)
            with tempfile.TemporaryFile() as stdin:
                stdin.write(('Mode: task\n\n' + text).encode('utf-8'))
                stdin.flush()
                stdin.seek(0)
                status, _ = supervisor.execute(command, options['timeout'], log, stdin=stdin)
            if supervisor.interrupted:
                say('TASK INTERRUPTED (signal %s); changes may be partial.' % supervisor.interrupted)
                return 128 + supervisor.interrupted
            if supervisor.timed_out:
                say('TASK TIMED OUT; changes may be partial.')
                return 124
            if status:
                say('TASK FAILED (exit %s); changes may be partial.' % status)
            changed = sl.changed_paths(before, sl.snapshot(target.worktree))
            if changed:
                say('PROTECTED PATH CHANGED in the worktree: ' + ', '.join(changed) +
                    '. Do not merge until the user has checked them.')
            missing = not report.is_file()
            if missing and not status:
                say('NO REPORT: Codex did not write ' + str(report))
            summary = git_summary(target)
            sys.stdout.write(summary)
            sys.stdout.flush()
            log.write(summary.encode())
            if status:
                return status
            if changed or missing:
                return 3
            say('TASK PROCESS COMPLETED. Read ' + str(report) + ' and the diff; nothing was committed.')
            return 0
        except (OSError, sl.WrapperError) as error:
            say('TASK FAILED: ' + str(error))
            return 2


if __name__ == '__main__':
    sys.exit(main())
