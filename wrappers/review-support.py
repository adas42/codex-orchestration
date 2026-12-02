#!/usr/bin/python3
"""Validation, sandboxing and supervision for codex-review (no model calls in tests)."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import sandbox_lib as sl  # noqa: E402

PROGRAM = 'codex-review'
SUPPORT = str(sl.WRAPPERS / 'review-support.py')


def report(message, log=None):
    sl.say(PROGRAM, message, log)


# ------------------------------------------------- inside the sandbox

def git(*args, cwd=None, optional=False):
    result = subprocess.run([sl.GIT, *args], cwd=cwd, capture_output=True)
    if result.returncode and not optional:
        raise ValueError(result.stderr.decode(errors='replace').strip() or 'Git command failed')
    return result.stdout if result.returncode == 0 else b''


def fingerprint(repo):
    """Hash Git/index state plus actual nonignored file contents, not just status."""
    digest = hashlib.sha256()

    def add(data):
        digest.update(len(data).to_bytes(8, 'big'))
        digest.update(data)

    head = git('rev-parse', '--verify', 'HEAD', cwd=repo, optional=True)
    add(head)
    add(git('symbolic-ref', '-q', 'HEAD', cwd=repo, optional=True))
    index = git('ls-files', '--stage', '-z', cwd=repo)
    add(index)
    add(git('status', '--porcelain=v1', '-z', '--untracked-files=all',
            '--ignore-submodules=none', cwd=repo))
    paths = git('ls-files', '--cached', '--others', '--exclude-standard', '-z', cwd=repo)
    submodules = {entry.split(b'\t', 1)[1] for entry in index.split(b'\0')
                  if entry.startswith(b'160000 ')}
    for name in sorted(set(paths.split(b'\0')) - {b''}):
        add(name)
        path = os.path.join(os.fsencode(repo), name)
        try:
            metadata = os.lstat(path)
        except FileNotFoundError:
            add(b'missing')
            continue
        add(str(metadata.st_mode).encode())
        if stat.S_ISLNK(metadata.st_mode):
            add(os.readlink(path))
        elif stat.S_ISREG(metadata.st_mode):
            content = hashlib.sha256()
            with open(path, 'rb') as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    content.update(chunk)
            add(content.digest())
        elif stat.S_ISDIR(metadata.st_mode) and name in submodules:
            if os.path.lexists(os.path.join(path, b'.git')):
                add(fingerprint(path).encode())
            else:
                add(b'uninitialized submodule')
        else:
            raise ValueError('Cannot fingerprint special file: ' + os.fsdecode(path))
    if head != git('rev-parse', '--verify', 'HEAD', cwd=repo, optional=True):
        raise ValueError('HEAD changed while fingerprinting the repository')
    return digest.hexdigest()


def inspect_repo(mode, value):
    repo = os.fsdecode(git('rev-parse', '--show-toplevel').rstrip(b'\n'))
    os.chdir(repo)
    head = git('rev-parse', '--verify', 'HEAD', optional=True).decode().strip()
    branch = git('symbolic-ref', '--short', '-q', 'HEAD', optional=True).decode().strip()
    target = ''
    merge_base = ''
    if mode in ('base', 'commit'):
        target = git('rev-parse', '--verify', '--end-of-options', value + '^{commit}').decode().strip()
    if mode == 'base':
        if not head:
            raise ValueError('A base review requires an existing HEAD commit')
        merge_base = git('merge-base', '--all', target, head, optional=True).decode().strip()
        if not merge_base:
            raise ValueError('The requested base and HEAD have no merge base')
    result = dict(repo=repo, head=head, branch=branch, target=target, merge_base=merge_base)
    result['fingerprint'] = fingerprint(repo)
    if head != git('rev-parse', '--verify', 'HEAD', optional=True).decode().strip():
        raise ValueError('HEAD changed during preflight; retry the review')
    return result


# ------------------------------------------------- on the host

class ReviewTarget:
    def __init__(self, resolved, top, common, handoff, rules):
        self.resolved, self.top, self.common = resolved, top, common
        self.handoff, self.rules = handoff, rules


def prepare_review(repo_value, handoff_value):
    codes = sl.codes_root()
    resolved = sl.real_path(repo_value, 'Repository')
    if not sl.under(resolved, codes):
        raise sl.WrapperError('repository is outside the allowed code tree')
    try:
        lines = sl.preflight_git(resolved, 'rev-parse', '--path-format=absolute',
                                 '--show-toplevel', '--git-common-dir').splitlines()
    except sl.WrapperError as error:
        raise sl.WrapperError('Git metadata is inaccessible. Worktree and common repository must both be '
                              'under the allowed codes tree; external paths require explicit approval. ('
                              + str(error) + ')')
    if len(lines) != 2:
        raise sl.WrapperError('Unexpected git rev-parse output in ' + str(resolved))
    top, common = (Path(line).resolve() for line in lines)
    for path in (top, common):
        if not sl.under(path, codes):
            raise sl.WrapperError('Repository or its Git metadata is outside the allowed code tree: ' + str(path))
    repo = common.parent if common.name == '.git' else common
    handoff = sl.resolve_handoff(handoff_value) if handoff_value else None
    return ReviewTarget(resolved, top, common, handoff, sl.repo_rules_file(sl.REVIEW_STATE, repo))


def review_sandbox(target, protected):
    """Reviewer paths: its state, the repo only, optional handoff (all at real paths)."""
    sandbox = sl.codex_sandbox('/home/reviewer', sl.REVIEW_STATE, protected, ('review-logs',))
    sandbox.ro(sl.WRAPPERS)
    if target is not None:
        sandbox.ro(target.top)
        if not sl.under(target.common, target.top):
            sandbox.ro(target.common)
        if target.handoff:
            sandbox.ro(target.handoff)
    return sandbox


def review_state():
    return sl.prepare_state(sl.REVIEW_STATE, hidden=('review-logs',), skip=('wrappers',))


def check_location():
    # The wrappers must sit inside the reviewer state, where they are read-only.
    expected = sl.REVIEW_STATE.resolve() / 'wrappers'
    if sl.WRAPPERS != expected:
        raise sl.WrapperError('the wrappers must live in ' + str(expected))


def version():
    protected = review_state()
    sl.write_run_file(sl.REVIEW_STATE)
    command = review_sandbox(None, protected).command('/tmp', [sl.native(), '--version'])
    return subprocess.call(command, env={}, stdin=subprocess.DEVNULL)


SELF_TEST_REVIEW = r'''
set -eu
repo=$1 home=$2 codes=$3 worker_state=$4 state=$5
test "$(cat "$repo/example.txt")" = original
if (printf bad > "$repo/write-probe") 2>/dev/null; then echo "FAIL: repository mount is writable" >&2; exit 1; fi
test ! -e "$home"
test ! -e "$codes"
test ! -e "$worker_state"
if (touch "$state/wrappers/write-probe") 2>/dev/null; then echo "FAIL: wrappers mount is writable" >&2; exit 1; fi
if (printf bad >> "$state/config.toml") 2>/dev/null; then echo "FAIL: config.toml is writable" >&2; exit 1; fi
if (printf bad >> "$state/run/current.md") 2>/dev/null; then echo "FAIL: run file is writable" >&2; exit 1; fi
test -z "$(ls -A "$state/review-logs")"
probe=$(mktemp "$state/.write-test.XXXXXXXX")
rm -- "$probe"
touch /tmp/write-probe
echo "PASS: repo readable, not writable; codes, host home and worker state hidden;"
echo "      wrappers and config read-only; old logs hidden; state and /tmp writable."
'''
SELF_TEST_WORKTREE = r'''
set -eu
test "$(git branch --show-current)" = review-test
git diff --exit-code -- example.txt >/dev/null && exit 1
git diff -- example.txt | grep -q "+changed"
common=$(git rev-parse --git-common-dir)
if (touch "$common/write-probe") 2>/dev/null; then echo "FAIL: worktree metadata is writable" >&2; exit 1; fi
echo "PASS: linked worktree branch and diff readable; common Git metadata read-only."
'''


def self_test():
    protected = review_state()
    sl.write_run_file(sl.REVIEW_STATE)
    env = dict(PATH='/usr/bin:/bin', GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1', HOME='/nonexistent')
    with tempfile.TemporaryDirectory(prefix='codex-review-self-test-') as temp:
        fixture = Path(temp).resolve()
        main = fixture / 'main'
        worktree = fixture / 'worktree'

        def host_git(*args):
            subprocess.run([sl.GIT, *args], check=True, env=env, capture_output=True)

        host_git('-c', 'init.defaultBranch=main', 'init', '--quiet', '--template=', str(main))
        (main / 'example.txt').write_text('original\n')
        host_git('-C', str(main), 'add', 'example.txt')
        host_git('-C', str(main), '-c', 'user.name=SandboxTest', '-c', 'user.email=test@example.invalid',
                 '-c', 'core.hooksPath=/dev/null', 'commit', '--quiet', '-m', 'initial')
        host_git('-C', str(main), '-c', 'core.hooksPath=/dev/null', 'worktree', 'add', '--quiet',
                 '-b', 'review-test', str(worktree))
        (worktree / 'example.txt').write_text('changed\n')
        target = ReviewTarget(main, main, main / '.git', None, None)
        command = review_sandbox(target, protected).command(main, [
            '/bin/bash', '-c', SELF_TEST_REVIEW, 'self-test', str(main),
            os.path.expanduser('~'), str(sl.CODES), str(sl.WORKER_STATE), str(sl.REVIEW_STATE)])
        status = subprocess.call(command, env={}, stdin=subprocess.DEVNULL)
        if status:
            return status
        target = ReviewTarget(worktree, worktree, main / '.git', None, None)
        command = review_sandbox(target, protected).command(worktree, ['/bin/bash', '-c', SELF_TEST_WORKTREE])
        return subprocess.call(command, env={}, stdin=subprocess.DEVNULL)


def check(args):
    prepare_review(args.repo, None)
    print('PREFLIGHT PASSED: repository/worktree Git metadata is accessible in the read-only sandbox. '
          'No review was run.')
    return 0


def run(args):
    supervisor = sl.Supervisor()
    deadline = time.monotonic() + args.timeout
    supervisor.install()
    target = prepare_review(args.repo, args.handoff)
    binary = sl.native()
    protected = review_state()
    sl.write_run_file(sl.REVIEW_STATE, target.rules, target.handoff)
    sandbox = review_sandbox(target, protected)
    probe = sandbox.command(target.resolved, [sl.PYTHON, '-I', SUPPORT, 'inspect',
                                              args.mode, args.value])
    status, output = supervisor.execute(probe, max(0, deadline - time.monotonic()))
    if status:
        report('PREFLIGHT FAILED (exit %s); no review was run.\n' % status +
               output.decode(errors='replace'))
        return status
    before = json.loads(output)
    # Pin the base/commit to the validated object even if the named ref moves.
    argv = [binary, '--sandbox', 'read-only', '--ask-for-approval', 'never', 'review', '--' + args.mode]
    if before['target']:
        argv.append(before['target'])
    review = sandbox.command(target.resolved, argv)
    fd, log_path = sl.open_log(sl.REVIEW_STATE / 'review-logs', 'review-')
    with os.fdopen(fd, 'wb') as log:
        report('Repository: ' + json.dumps(before['repo']), log)
        report('Branch: ' + json.dumps(before['branch'] or '(detached)') +
               '; HEAD: ' + (before['head'] or '(unborn)'), log)
        report('Scope: --' + args.mode + (' ' + json.dumps(args.value) if args.value else ''), log)
        if before['target']:
            report('Resolved target: ' + before['target'], log)
        if before['merge_base']:
            report('Merge base: ' + before['merge_base'].replace('\n', ', '), log)
        report('Handoff: ' + (str(target.handoff) if target.handoff else '(none)'), log)
        report('Repo rules: ' + (str(target.rules) if target.rules else '(none for this repo)'), log)
        report('PREFLIGHT PASSED. Starting review; timeout: %s seconds.' % args.timeout, log)
        report('Output log: ' + log_path, log)
        try:
            status, _ = supervisor.execute(review, max(0, deadline - time.monotonic()), log)
            if supervisor.interrupted:
                report('REVIEW INTERRUPTED (signal %s); output may be incomplete.' %
                       supervisor.interrupted, log)
                return 128 + supervisor.interrupted
            if supervisor.timed_out:
                report('REVIEW TIMED OUT; output may be incomplete.', log)
                return 124
            elif status:
                report('REVIEW FAILED (exit %s); output may be incomplete.' % status, log)
            # Fingerprint without revalidating the target: a changed HEAD may no
            # longer share a merge base, but that must still be reported as stale.
            after_probe = sandbox.command(target.resolved, [sl.PYTHON, '-I', SUPPORT,
                                                            'inspect', 'uncommitted', ''])
            after_status, after_output = supervisor.execute(
                after_probe, max(0, deadline - time.monotonic()))
            if supervisor.interrupted:
                report('REVIEW INTERRUPTED during final verification.', log)
                return 128 + supervisor.interrupted
            if after_status:
                report('REVIEW UNVERIFIED: final repository state could not be read.\n' +
                       after_output.decode(errors='replace'), log)
                return status or (124 if supervisor.timed_out else 3)
            after = json.loads(after_output)
            if before['fingerprint'] != after['fingerprint'] or before['repo'] != after['repo']:
                report('REVIEW STALE: repository changed during review; rerun it.', log)
                return status or 3
            if status == 0:
                report('REVIEW PROCESS COMPLETED; repository fingerprint unchanged. '
                       'Inspect the output for findings; exit 0 does not mean no findings.', log)
            return status
        except (OSError, ValueError) as error:
            report('REVIEW FAILED: ' + str(error), log)
            return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    inspect = commands.add_parser('inspect')
    inspect.add_argument('mode', choices=('base', 'commit', 'uncommitted'))
    inspect.add_argument('value')
    commands.add_parser('version')
    commands.add_parser('self-test')
    checker = commands.add_parser('check')
    checker.add_argument('--repo', required=True)
    runner = commands.add_parser('run')
    runner.add_argument('--repo', required=True)
    runner.add_argument('--mode', required=True, choices=('base', 'commit', 'uncommitted'))
    runner.add_argument('--value', default='')
    runner.add_argument('--timeout', type=int, required=True)
    runner.add_argument('--handoff', default='')
    args = parser.parse_args()
    try:
        if args.action == 'inspect':
            print(json.dumps(inspect_repo(args.mode, args.value)))
            return 0
        check_location()
        sl.require_runtime()
        if args.action == 'version':
            return version()
        if args.action == 'self-test':
            return self_test()
        if args.action == 'check':
            return check(args)
        return run(args)
    except (OSError, ValueError, sl.WrapperError, subprocess.CalledProcessError) as error:
        report(str(error))
        return 2


if __name__ == '__main__':
    sys.exit(main())
