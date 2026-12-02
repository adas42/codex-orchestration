"""Shared fixtures for the wrapper tests: a disposable install, codes tree and fake Codex.

No credentials, no model calls. Real Bubblewrap and Git.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
NATIVE_REL = ('lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor/'
              'x86_64-unknown-linux-musl/bin/codex')

# The fake Codex runs inside the sandbox. CODEX_HOME is its state folder.
# A 'test-script' file in the state folder is executed first (probes).
FAKE_CODEX = r'''#!/usr/bin/python3
import json, os, pathlib, signal, subprocess, sys, time
argv = sys.argv[1:]
if argv[-1:] == ["--version"]:
    print("codex-fake 0.0")
    sys.exit(0)
state = pathlib.Path(os.environ["CODEX_HOME"])
if "exec" in argv:
    (state / "seen-prompt").write_text(sys.stdin.read())
script = state / "test-script"
if script.exists():
    exec(script.read_text())
mode_file = state / "test-mode"
mode = mode_file.read_text() if mode_file.exists() else "success"
(state / "seen-args").write_text(json.dumps(argv))
print("synthetic review output", flush=True)
print("synthetic stderr", file=sys.stderr, flush=True)
if mode == "pause":
    while not (state / "release").exists():
        time.sleep(0.02)
elif mode == "hang":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    subprocess.Popen([sys.executable, "-c", ''' + repr('''
import os, pathlib, signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGINT, signal.SIG_IGN)
p = pathlib.Path(os.environ["CODEX_HOME"]) / "heartbeat"
while True:
    p.write_text(str(time.time_ns()))
    time.sleep(0.02)
''') + r'''])
    while True:
        time.sleep(1)
elif mode.startswith("exit-"):
    sys.exit(int(mode.split("-")[1]))
if "--output-last-message" in argv and mode != "no-report":
    pathlib.Path(argv[argv.index("--output-last-message") + 1]).write_text("## Summary\nsynthetic\n")
if (state / "exit-status").exists():
    sys.exit(int((state / "exit-status").read_text()))
'''

PROBE_HELPERS = r'''
def readonly(path):
    return bool(os.statvfs(path).f_flag & os.ST_RDONLY)

def can_write(path):
    try:
        with open(path, "a") as handle:
            handle.write("")
        return True
    except OSError:
        return False

def run_file():
    text = (state / "run" / "current.md").read_text()
    lines = dict(line.split(": ", 1) for line in text.splitlines() if ": " in line)
    return lines["Repo rules file"], lines["Handoff folder"]

probe = {}
'''


class Install:
    """A disposable installation layout with all wrappers and a fake Codex."""

    def __init__(self, root):
        self.root = root
        self.install = root / 'install'
        self.review_state = self.install / '.codex'
        self.wrappers = self.review_state / 'wrappers'
        self.worker_state = self.install / 'state'
        self.codes = root / 'codes'
        self.conda = root / 'conda'
        self.handoff_root = self.codes / '.agent-handoff'
        for path in (self.wrappers, self.worker_state, self.codes, self.conda / 'envs', self.handoff_root):
            path.mkdir(parents=True, exist_ok=True)
        (self.install / 'bin').mkdir()
        self.native = self.install / NATIVE_REL
        (self.wrappers / 'site.json').write_text(json.dumps({
            'name': 'test', 'install': str(self.install), 'codes': str(self.codes),
            'conda_roots': [str(self.conda)], 'codex': str(self.native),
            'codex_read': [str(self.install / 'lib')], 'extra_path': [],
            'launcher': str(self.install / 'bin/codex')}))
        for name in ('sandbox_lib.py', 'review-support.py', 'task-support.py', 'locked-codex.py'):
            shutil.copyfile(HERE / name, self.wrappers / name)
        for name in ('codex-review', 'codex-task'):
            shutil.copyfile(HERE / name, self.wrappers / name)
            (self.wrappers / name).chmod(0o700)
        self.native.parent.mkdir(parents=True)
        self.native.write_text(FAKE_CODEX)
        self.native.chmod(0o700)
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                        GIT_AUTHOR_NAME='Test', GIT_AUTHOR_EMAIL='test@example.invalid',
                        GIT_COMMITTER_NAME='Test', GIT_COMMITTER_EMAIL='test@example.invalid')

    def git(self, repo, *args):
        return subprocess.check_output(['/usr/bin/git', '-C', str(repo), *args], env=self.env,
                                       stderr=subprocess.PIPE).decode().strip()

    def make_repo(self, path, files=None):
        path.mkdir(parents=True)
        self.git(path, 'init', '-q', '--template=', '-b', 'main')
        for name, text in (files or {'file': 'initial\n'}).items():
            (path / name).parent.mkdir(parents=True, exist_ok=True)
            (path / name).write_text(text)
        self.git(path, 'add', '.')
        self.git(path, '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'initial')
        return path
