"""End-to-end codex-review tests with real Bubblewrap/Git and a synthetic reviewer."""

import json
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

from testsupport import Install, PROBE_HELPERS


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='codex-review-tests-')
        self.addCleanup(self.temp.cleanup)
        self.fixture = Install(Path(self.temp.name).resolve())
        self.state = self.fixture.review_state
        self.codes = self.fixture.codes
        self.wrapper = self.fixture.wrappers / 'codex-review'
        self.env = self.fixture.env
        self.repo = self.fixture.make_repo(self.codes / 'repo with spaces')
        (self.state / 'test-mode').write_text('success')

    def git(self, *args, repo=None):
        return self.fixture.git(repo or self.repo, *args)

    def invoke(self, *args, repo=None):
        return subprocess.run([str(self.wrapper), '--repo', str(repo or self.repo), *args],
                              env=self.env, capture_output=True, timeout=30)

    def start(self, mode='pause', *args):
        (self.state / 'test-mode').write_text(mode)
        process = subprocess.Popen([str(self.wrapper), '--repo', str(self.repo),
                                    *(args or ('--uncommitted',))], env=self.env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=True)

        def cleanup():
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=15)

        self.addCleanup(cleanup)
        deadline = time.monotonic() + 10
        marker = self.state / ('heartbeat' if mode == 'hang' else 'seen-args')
        while not marker.exists():
            if process.poll() is not None or time.monotonic() > deadline:
                self.fail('Reviewer did not start: ' + repr(process.communicate(timeout=2)))
            time.sleep(0.02)
        return process

    def finish(self, process):
        (self.state / 'release').touch()
        stdout, stderr = process.communicate(timeout=15)
        return process.returncode, stdout + stderr

    def logs(self):
        return list((self.state / 'review-logs').glob('*.log'))

    def test_rejects_ambiguous_and_empty_arguments(self):
        cases = [('--check', '--uncommitted'), ('--check', '--base', 'main'),
                 ('--check', '--check'), ('--uncommitted', '--uncommitted'),
                 ('--base', 'main', '--commit', 'HEAD'), ('--base', ''),
                 ('--commit', ''), ('--base',), ('--repo', ''),
                 ('--repo', str(self.repo)), ('--timeout', '0', '--uncommitted'),
                 ('--timeout', '-1', '--uncommitted'), ('--timeout', '', '--uncommitted'),
                 ('--timeout', '1', '--timeout', '2', '--uncommitted'),
                 ('--check', '--timeout', '1'), ('--handoff', '', '--uncommitted'),
                 ('--check', '--handoff', str(self.codes))]
        for args in cases:
            with self.subTest(args=args):
                self.assertEqual(self.invoke(*args).returncode, 2)
        self.assertFalse((self.state / 'seen-args').exists())
        for args in (('--help', 'junk'), ('',)):
            self.assertEqual(subprocess.run([str(self.wrapper), *args], capture_output=True).returncode, 2)

    def test_check_explicitly_reports_no_review(self):
        result = self.invoke('--check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'No review was run', result.stdout)
        self.assertFalse((self.state / 'seen-args').exists())

    def test_repo_outside_codes_is_rejected(self):
        outside = self.fixture.make_repo(self.fixture.root / 'outside')
        result = self.invoke('--uncommitted', repo=outside)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'outside the allowed code tree', result.stderr)

    def test_invalid_targets_do_not_launch(self):
        for mode, target in (('--base', 'nonexistent'), ('--commit', 'nonexistent'),
                             ('--commit', 'HEAD:file')):
            with self.subTest(mode=mode, target=target):
                result = self.invoke(mode, target)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b'PREFLIGHT FAILED', result.stderr)
        self.assertFalse((self.state / 'seen-args').exists())

    def test_unrelated_base_does_not_launch(self):
        self.git('checkout', '--orphan', 'other')
        self.git('-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'other root')
        result = self.invoke('--base', 'main')
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'no merge base', result.stderr)
        self.assertFalse((self.state / 'seen-args').exists())

    def test_base_and_commit_are_pinned(self):
        expected = self.git('rev-parse', 'HEAD')
        for mode in ('--base', '--commit'):
            with self.subTest(mode=mode):
                result = self.invoke(mode, 'main')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected.encode(), result.stderr)
                self.assertIn(b'Branch: "main"', result.stderr)
                self.assertIn(b'REVIEW PROCESS COMPLETED', result.stderr)
                argv = json.loads((self.state / 'seen-args').read_text())
                self.assertEqual(argv[-2:], [mode, expected])
        for path in self.logs():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIn('synthetic stderr', path.read_text())

    def test_reviewer_sees_only_repo_handoff_and_rules(self):
        self.fixture.make_repo(self.codes / 'other')
        handoff = self.fixture.handoff_root / 'repo-task'
        handoff.mkdir()
        (handoff / 'prompt.md').write_text('## Goal\nprobe\n')
        (self.state / 'repo-rules').mkdir()
        (self.state / 'repo-rules' / 'repo with spaces.md').write_text('# Review rules: probe\n')
        (self.state / 'review-logs').mkdir(exist_ok=True)
        (self.state / 'review-logs' / 'old.log').write_text('old secret review\n')
        (self.state / 'AGENTS.md').write_text('# Reviewer rules\n')
        (self.state / 'test-script').write_text(PROBE_HELPERS + '''
codes = %r
repo = %r
rules, handoff = run_file()
probe["other_hidden"] = not os.path.exists(os.path.join(codes, "other"))
probe["other_handoffs_hidden"] = os.listdir(os.path.join(codes, ".agent-handoff")) == ["repo-task"]
probe["repo_readable"] = os.path.exists(os.path.join(repo, "file"))
probe["repo_readonly"] = readonly(repo)
probe["handoff_prompt"] = open(os.path.join(handoff, "prompt.md")).read()
probe["handoff_readonly"] = readonly(handoff)
probe["rules"] = open(rules).read()
probe["run_file_readonly"] = not can_write(str(state / "run" / "current.md"))
probe["agents_readonly"] = not can_write(str(state / "AGENTS.md"))
probe["config_readonly"] = not can_write(str(state / "config.toml"))
probe["rules_tree_readonly"] = readonly(str(state / "repo-rules"))
probe["old_logs_hidden"] = os.listdir(str(state / "review-logs")) == []
probe["worker_state_hidden"] = not os.path.exists(%r)
(state / "probe.json").write_text(json.dumps(probe))
''' % (str(self.codes), str(self.repo), str(self.fixture.worker_state)))
        result = self.invoke('--uncommitted', '--handoff', str(handoff))
        self.assertEqual(result.returncode, 0, result.stderr)
        probe = json.loads((self.state / 'probe.json').read_text())
        self.assertEqual(probe.pop('handoff_prompt'), '## Goal\nprobe\n')
        self.assertEqual(probe.pop('rules'), '# Review rules: probe\n')
        self.assertTrue(all(probe.values()), probe)

    def test_handoff_outside_root_is_rejected(self):
        outside = self.codes / 'not-handoff'
        outside.mkdir()
        result = self.invoke('--uncommitted', '--handoff', str(outside))
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'Handoff folder must be', result.stderr)
        self.assertFalse((self.state / 'seen-args').exists())

    def test_version_and_self_test(self):
        result = subprocess.run([str(self.wrapper), '--version'], env=self.env, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'codex-fake', result.stdout)
        result = subprocess.run([str(self.wrapper), '--self-test'], env=self.env, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count(b'PASS'), 2, result.stdout)

    def test_existing_dirty_files_are_not_false_positives(self):
        (self.repo / 'file').write_text('staged\n')
        self.git('add', 'file')
        (self.repo / 'file').write_text('unstaged\n')
        (self.repo / 'odd\nname').write_text('untracked\n')
        result = self.invoke('--uncommitted')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unborn_repository_supports_uncommitted_review(self):
        self.git('checkout', '--orphan', 'unborn')
        result = self.invoke('--uncommitted')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'HEAD: (unborn)', result.stderr)
        result = self.invoke('--base', 'main')
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'existing HEAD', result.stderr)

    def test_moving_base_ref_keeps_pinned_scope(self):
        original = self.git('rev-parse', 'HEAD')
        self.git('-c', 'core.hooksPath=/dev/null', 'commit', '--allow-empty', '-qm', 'next')
        target = self.git('rev-parse', 'HEAD')
        self.git('branch', 'base')
        process = self.start('pause', '--base', 'base')
        self.git('update-ref', 'refs/heads/base', original)
        status, output = self.finish(process)
        self.assertEqual(status, 0, output)
        self.assertEqual(json.loads((self.state / 'seen-args').read_text())[-1], target)

    def test_changed_head_without_merge_base_is_stale(self):
        process = self.start('pause', '--base', 'main')
        self.git('checkout', '--orphan', 'other')
        self.git('-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'unrelated')
        status, output = self.finish(process)
        self.assertEqual(status, 3, output)
        self.assertIn(b'REVIEW STALE', output)

    def test_submodule_content_changes_are_stale(self):
        source = self.codes / 'submodule-source'
        self.git('clone', '-q', str(self.repo), str(source))
        self.git('-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(source), 'sub')
        self.git('-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'submodule')
        (self.repo / 'sub/file').write_text('already dirty\n')
        process = self.start()
        (self.repo / 'sub/file').write_text('new dirty contents\n')
        status, output = self.finish(process)
        self.assertEqual(status, 3, output)
        self.assertIn(b'REVIEW STALE', output)

    def test_changes_during_review_mark_it_stale(self):
        mutations = {
            'tracked': lambda: (self.repo / 'file').write_text('different dirty contents\n'),
            'untracked': lambda: (self.repo / 'new').write_text('different untracked contents\n'),
            'index': lambda: self.git('add', 'file'),
            'head': lambda: self.git('-c', 'core.hooksPath=/dev/null', 'commit', '--allow-empty', '-qm', 'advance'),
            'branch': lambda: self.git('checkout', '-b', 'new-branch'),
            'mode': lambda: (self.repo / 'file').chmod(0o755),
            'symlink': lambda: ((self.repo / 'link').unlink(), (self.repo / 'link').symlink_to('new')),
        }
        for name, mutate in mutations.items():
            with self.subTest(change=name):
                (self.state / 'release').unlink(missing_ok=True)
                (self.state / 'seen-args').unlink(missing_ok=True)
                (self.repo / 'file').write_text('dirty\n')
                (self.repo / 'new').write_text('untracked\n')
                if not (self.repo / 'link').is_symlink():
                    (self.repo / 'link').symlink_to('file')
                process = self.start()
                mutate()
                status, output = self.finish(process)
                self.assertEqual(status, 3, output)
                self.assertIn(b'REVIEW STALE', output)
                self.assertNotIn(b'REVIEW PROCESS COMPLETED', output)

    def test_failed_final_verification_is_not_success(self):
        process = self.start()
        (self.repo / '.git').rename(self.repo / 'hidden-git')
        status, output = self.finish(process)
        self.assertEqual(status, 3, output)
        self.assertIn(b'REVIEW UNVERIFIED', output)

    def test_native_failures_preserve_status_and_output(self):
        for status in (7, 124):
            with self.subTest(status=status):
                (self.state / 'test-mode').write_text('exit-' + str(status))
                result = self.invoke('--uncommitted')
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertIn(b'REVIEW FAILED', result.stderr)
                self.assertNotIn(b'TIMED OUT', result.stderr)
                self.assertIn(b'synthetic review output', result.stdout)

    def test_native_failure_is_preserved_when_stale(self):
        (self.state / 'exit-status').write_text('7')
        process = self.start()
        (self.repo / 'file').write_text('changed\n')
        status, output = self.finish(process)
        self.assertEqual(status, 7, output)
        self.assertIn(b'REVIEW FAILED', output)
        self.assertIn(b'REVIEW STALE', output)

    def assert_stopped(self):
        heartbeat = self.state / 'heartbeat'
        old = heartbeat.read_bytes()
        time.sleep(0.15)
        self.assertEqual(heartbeat.read_bytes(), old, 'Review descendant survived termination')
        self.assertIn('synthetic review output', self.logs()[0].read_text())

    def test_timeout_kills_descendants_and_keeps_output(self):
        process = self.start('hang', '--uncommitted', '--timeout', '1')
        status, output = self.finish(process)
        self.assertEqual(status, 124, output)
        self.assertIn(b'REVIEW TIMED OUT', output)
        self.assert_stopped()

    def test_signals_kill_descendants_and_keep_output(self):
        for signum in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=signum):
                for filename in ('heartbeat', 'seen-args'):
                    (self.state / filename).unlink(missing_ok=True)
                process = self.start('hang')
                process.send_signal(signum)
                status, output = self.finish(process)
                self.assertEqual(status, 128 + signum, output)
                self.assertIn(b'REVIEW INTERRUPTED', output)
                self.assert_stopped()

    def test_linked_worktree_and_subdirectory(self):
        worktree = self.codes / 'linked'
        self.git('-c', 'core.hooksPath=/dev/null', 'worktree', 'add', '-qb', 'linked', str(worktree))
        (worktree / 'subdirectory').mkdir()
        result = self.invoke('--base', 'main', repo=worktree / 'subdirectory')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(worktree).encode(), result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
