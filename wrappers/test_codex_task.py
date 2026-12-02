"""End-to-end worker tests (codex-task, locked-codex) with real Bubblewrap/Git and a fake Codex."""

import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from testsupport import Install, PROBE_HELPERS


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='codex-task-tests-')
        self.addCleanup(self.temp.cleanup)
        self.fixture = Install(Path(self.temp.name).resolve())
        self.state = self.fixture.worker_state
        self.codes = self.fixture.codes
        self.env = self.fixture.env
        self.task = self.fixture.wrappers / 'codex-task'
        self.launcher = self.fixture.wrappers / 'locked-codex.py'
        self.repo = self.fixture.make_repo(self.codes / 'proj', {
            'file': 'initial\n', '.vscode/settings.json': '{}\n', 'AGENTS.md': '# repo agents\n'})
        self.other = self.fixture.make_repo(self.codes / 'other')
        self.worktree = self.add_worktree('t')
        self.sibling = self.add_worktree('u')
        self.handoff = self.fixture.handoff_root / 'proj-t'
        self.handoff.mkdir()
        (self.handoff / 'prompt.md').write_text('## Goal\nprobe\n')
        (self.state / 'repo-rules').mkdir()
        (self.state / 'repo-rules' / 'proj.md').write_text('# Repo rules: proj\n')
        (self.state / 'AGENTS.md').write_text('# Worker rules\n')
        (self.fixture.conda / 'envs' / 'marker').write_text('env\n')

    def add_worktree(self, name):
        path = self.repo / '.worktrees' / name
        self.fixture.git(self.repo, '-c', 'core.hooksPath=/dev/null', 'worktree', 'add', '-q',
                         '-b', 'codex/' + name, str(path))
        return path

    def run_task(self, *extra, prompt=None, worktree=None, handoff=None, timeout=60):
        args = [str(self.task), '--worktree', str(worktree or self.worktree),
                '--handoff', str(handoff or self.handoff),
                '--prompt-file', str(prompt or self.handoff / 'prompt.md'), *extra]
        return subprocess.run(args, env=self.env, capture_output=True, timeout=timeout)

    def run_launcher(self, *args):
        return subprocess.run(['/usr/bin/python3', '-I', str(self.launcher), *args], env=self.env,
                              capture_output=True, timeout=60, stdin=subprocess.DEVNULL)

    def script(self, body):
        (self.state / 'test-script').write_text(PROBE_HELPERS + body)

    def test_task_sandbox_boundaries(self):
        self.script('''
wt, repo, codes, handoff = %r, %r, %r, %r
probe["write_new"] = can_write(os.path.join(wt, "new.txt"))
probe["edit_tracked"] = can_write(os.path.join(wt, "file"))
probe["handoff_writable"] = can_write(os.path.join(handoff, "out.txt"))
probe["sibling_hidden"] = not os.path.exists(os.path.join(repo, ".worktrees", "u"))
probe["main_files_hidden"] = not os.path.exists(os.path.join(repo, "file"))
probe["other_repo_hidden"] = not os.path.exists(os.path.join(codes, "other"))
probe["other_handoffs_hidden"] = os.listdir(os.path.join(codes, ".agent-handoff")) == ["proj-t"]
probe["common_readonly"] = readonly(os.path.join(repo, ".git"))
probe["vscode_readonly"] = readonly(os.path.join(wt, ".vscode"))
probe["pointer_readonly"] = not can_write(os.path.join(wt, ".git"))
probe["repo_agents_readonly"] = not can_write(os.path.join(wt, "AGENTS.md"))
probe["state_agents_readonly"] = not can_write(str(state / "AGENTS.md"))
probe["state_writable"] = can_write(str(state / "scratch"))
probe["review_state_hidden"] = not os.path.exists(%r)
probe["conda_readonly"] = readonly(%r) and os.path.exists(os.path.join(%r, "envs", "marker"))
rules, run_handoff = run_file()
probe["rules"] = open(rules).read() == "# Repo rules: proj\\n"
probe["run_handoff"] = run_handoff == handoff
probe["run_file_readonly"] = not can_write(str(state / "run" / "current.md"))
status = subprocess.run(["git", "status", "--short"], cwd=wt, capture_output=True)
probe["git_status_works"] = status.returncode == 0
commit = subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qam", "x"],
                        cwd=wt, capture_output=True)
probe["commit_fails"] = commit.returncode != 0
(state / "probe.json").write_text(json.dumps(probe))
''' % (str(self.worktree), str(self.repo), str(self.codes), str(self.handoff),
       str(self.fixture.review_state), str(self.fixture.conda), str(self.fixture.conda)))
        result = self.run_task()
        self.assertEqual(result.returncode, 0, result.stderr)
        probe = json.loads((self.state / 'probe.json').read_text())
        self.assertTrue(all(probe.values()), probe)
        self.assertTrue((self.state / 'seen-prompt').read_text().startswith('Mode: task\n\n## Goal'))
        self.assertTrue((self.handoff / 'report.md').is_file())
        self.assertIn(b'TASK PROCESS COMPLETED', result.stderr)
        self.assertIn(b'new.txt', result.stdout)
        argv = json.loads((self.state / 'seen-args').read_text())
        self.assertIn('exec', argv)
        self.assertEqual(argv[argv.index('--cd') + 1], str(self.worktree))
        self.assertEqual(argv[-1], '-')
        self.assertEqual(self.fixture.git(self.repo, 'rev-list', '--count', 'codex/t'), '1')

    def test_read_only_extras(self):
        self.script('''
other = %r
probe["visible"] = os.path.exists(os.path.join(other, "file"))
probe["readonly"] = readonly(other)
(state / "probe.json").write_text(json.dumps(probe))
''' % str(self.other))
        result = self.run_task('--read-only', str(self.other))
        self.assertEqual(result.returncode, 0, result.stderr)
        probe = json.loads((self.state / 'probe.json').read_text())
        self.assertTrue(all(probe.values()), probe)

    def test_rejected_inputs_do_not_launch(self):
        outside_handoff = self.codes / 'elsewhere'
        outside_handoff.mkdir()
        (outside_handoff / 'prompt.md').write_text('x\n')
        stray_prompt = self.codes / 'prompt.md'
        stray_prompt.write_text('x\n')
        outside = self.fixture.root / 'outside'
        outside.mkdir()
        cases = {
            'main checkout': dict(worktree=self.repo),
            'outside codes': dict(worktree=outside),
            'handoff outside root': dict(handoff=outside_handoff, prompt=outside_handoff / 'prompt.md'),
            'prompt outside handoff': dict(prompt=stray_prompt),
        }
        for name, kwargs in cases.items():
            with self.subTest(case=name):
                result = self.run_task(**kwargs)
                self.assertEqual(result.returncode, 2, result.stderr)
        for args in (('--read-only', str(self.fixture.root)), ('--timeout', '0'),
                     ('--timeout', '1', '--timeout', '2'), ('--bogus',)):
            with self.subTest(args=args):
                self.assertEqual(self.run_task(*args).returncode, 2)
        (self.handoff / 'report.md').write_text('existing\n')
        result = self.run_task()
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'refusing to overwrite', result.stderr)
        self.assertFalse((self.state / 'seen-args').exists())

    def test_follow_up_pass_writes_numbered_report(self):
        (self.handoff / 'report.md').write_text('pass 1\n')
        (self.handoff / 'prompt-2.md').write_text('## Goal\nsecond pass\n')
        result = self.run_task(prompt=self.handoff / 'prompt-2.md')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.handoff / 'report-2.md').is_file())
        self.assertEqual((self.handoff / 'report.md').read_text(), 'pass 1\n')

    def test_missing_report_is_status_3(self):
        (self.state / 'test-mode').write_text('no-report')
        result = self.run_task()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn(b'NO REPORT', result.stderr)

    def test_created_protected_path_is_status_3(self):
        self.script('open(os.path.join(%r, ".envrc"), "w").write("export X=1\\n")\n' % str(self.worktree))
        result = self.run_task()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn(b'PROTECTED PATH CHANGED', result.stderr)
        self.assertIn(b'.envrc', result.stderr)

    def test_timeout_is_124_and_stops_descendants(self):
        (self.state / 'test-mode').write_text('hang')
        result = self.run_task('--timeout', '1')
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn(b'TASK TIMED OUT', result.stderr)
        heartbeat = self.state / 'heartbeat'
        old = heartbeat.read_bytes()
        time.sleep(0.15)
        self.assertEqual(heartbeat.read_bytes(), old, 'Task descendant survived termination')
        self.assertTrue(list((self.state / 'task-logs').glob('task-*.log')))

    def test_launcher_checks(self):
        result = self.run_launcher('--check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b'PASS: read-only mode', result.stdout)
        self.assertIn(b'not the locked launcher', result.stderr)
        result = self.run_launcher('--worktree', str(self.worktree), '--handoff', str(self.handoff), '--check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b'PASS: worktree mode', result.stdout)

    def test_launcher_worktree_mode(self):
        result = self.run_launcher('--worktree', str(self.worktree), '--handoff', str(self.handoff),
                                   '--', '--model', 'x')
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads((self.state / 'seen-args').read_text())
        self.assertEqual(argv[argv.index('--cd') + 1], str(self.worktree))
        self.assertEqual(argv[-2:], ['--model', 'x'])
        self.assertNotIn('--disable', argv)
        self.assertIn(b'no report', result.stderr)
        self.script('open(os.path.join(%r, ".envrc"), "w").write("x\\n")\n' % str(self.worktree))
        result = self.run_launcher('--worktree', str(self.worktree), '--handoff', str(self.handoff))
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn(b'PROTECTED PATH CHANGED', result.stderr)

    def test_launcher_read_only_mode_and_arguments(self):
        result = self.run_launcher('--version')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'codex-fake', result.stdout)
        result = self.run_launcher('exec', 'hello')
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads((self.state / 'seen-args').read_text())
        self.assertEqual(argv[:2], ['--disable', 'shell_tool'])
        for args in (('--worktree', str(self.worktree)),
                     ('--handoff', str(self.handoff)),
                     ('--worktree', str(self.worktree), '--handoff', str(self.handoff), 'login'),
                     ('--read-only', str(self.other)),
                     ('--check', '--', 'login'),
                     ('--install-launcher', '--check')):
            with self.subTest(args=args):
                self.assertEqual(self.run_launcher(*args).returncode, 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
