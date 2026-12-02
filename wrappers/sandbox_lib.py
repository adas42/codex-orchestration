#!/usr/bin/python3
"""Shared sandbox code for the Codex wrappers (codex-review, codex-task, locked-codex).

Every Codex process runs inside a sandbox with an explicit list of paths and
their access. There is no unsandboxed fallback. Machine-specific paths come
from site.json next to this file (written by install.py; read-only inside
the sandbox). Design: docs/DESIGN.md in the codex-orchestration repo.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time

WRAPPERS = Path(__file__).resolve().parent


def _load_site():
    try:
        with open(str(WRAPPERS / 'site.json')) as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        raise SystemExit('sandbox_lib: cannot read site.json next to the wrappers: %s' % error)


SITE = _load_site()
INSTALL = Path(SITE['install'])
CODES = Path(SITE['codes'])
CONDA_ROOTS = tuple(Path(path) for path in SITE.get('conda_roots', ()))
CODEX = Path(SITE['codex'])                       # may be a symlink (Homebrew); resolved at launch
CODEX_READ = tuple(Path(path) for path in SITE['codex_read'])
EXTRA_PATH = tuple(SITE.get('extra_path', ()))
LAUNCHER = Path(SITE['launcher']) if SITE.get('launcher') else None

REVIEW_STATE = INSTALL / '.codex'
WORKER_STATE = INSTALL / 'state'
HANDOFF_DIRNAME = '.agent-handoff'
RUN_FILE = 'run/current.md'

BWRAP = '/usr/bin/bwrap'
PYTHON = '/usr/bin/python3'
GIT = '/usr/bin/git'

# Codex's own sandbox mode for workers, inside ours. If it does not work
# inside our sandbox, switch to 'danger-full-access': our sandbox remains
# the boundary.
WORKER_INNER_SANDBOX = 'workspace-write'

RUNTIME_PATHS = ('/usr', '/bin', '/sbin', '/lib', '/lib64',
                 '/etc/ssl/certs', '/etc/pki', '/etc/resolv.conf', '/etc/hosts',
                 '/etc/nsswitch.conf', '/etc/gai.conf', '/etc/ld.so.cache')

# Configuration files in a state folder that must stay read-only.
CONFIG_NAME = re.compile(r'(?:.*\.toml|.*\.rules|(?:config|settings|requirements)(?:[._-].*)?\.json'
                         r'|AGENTS(?:\.override)?\.md|\.env(?:\..*)?)$')
# Whole state subtrees that stay read-only, including future files.
PROTECTED_STATE_TREES = ('config', 'rules', 'repo-rules', 'run')

# Worktree paths that run or instruct something when the user or an agent
# opens the worktree. Read-only in the sandbox when they exist; a post-run
# check catches creation or replacement.
WORKTREE_PROTECTED = ('.git', '.envrc', '.env', '.vscode', '.claude', '.githooks',
                      '.pre-commit-config.yaml', '.mcp.json',
                      'CLAUDE.md', 'CLAUDE.local.md', 'AGENTS.md', 'AGENTS.override.md')


class WrapperError(Exception):
    """A validation or setup failure. Callers report it and exit with status 2."""


def say(program, message, log=None):
    """Print a wrapper status message to stderr (and the log, if any)."""
    text = program + ': ' + message + '\n'
    print(text, end='', file=sys.stderr, flush=True)
    if log is not None:
        log.write(text.encode())
        log.flush()


# ---------------------------------------------------------------- paths

def under(path, root):
    return path == root or root in path.parents


def fixed_directory(path):
    """Require an existing directory that does not redirect through a symlink."""
    if not path.is_dir() or path.resolve() != path:
        raise WrapperError('Required directory is missing or redirects through a symlink: ' + str(path))


def real_path(value, what, directory=True):
    if not value:
        raise WrapperError(what + ' path is empty')
    try:
        path = Path(value).resolve(strict=True)
    except (OSError, RuntimeError):
        raise WrapperError(what + ' path is unavailable: ' + str(value))
    if directory and not path.is_dir():
        raise WrapperError(what + ' must be a directory: ' + str(value))
    if not directory and not path.is_file():
        raise WrapperError(what + ' must be a regular file: ' + str(value))
    return path


def codes_root():
    try:
        root = CODES.resolve(strict=True)
    except (OSError, RuntimeError):
        raise WrapperError('allowed code directory is unavailable')
    if not root.is_dir():
        raise WrapperError('allowed code directory is unavailable')
    return root


def native():
    """The Codex binary, resolved (a Homebrew symlink changes on upgrade)."""
    try:
        binary = CODEX.resolve(strict=True)
    except (OSError, RuntimeError):
        raise WrapperError('Native Codex executable is missing: ' + str(CODEX))
    if not (binary.is_file() and os.access(str(binary), os.X_OK)):
        raise WrapperError('Native Codex executable is missing: ' + str(binary))
    if not any(under(binary, root.resolve()) for root in CODEX_READ):
        raise WrapperError('Codex binary is outside codex_read in site.json: ' + str(binary))
    return binary


def require_runtime():
    if not (os.path.isfile(BWRAP) and os.access(BWRAP, os.X_OK)):
        raise WrapperError('Bubblewrap is required; refusing to run without isolation.')
    native()


def resolve_handoff(value):
    """A handoff folder is exactly one level below codes/.agent-handoff/."""
    root = codes_root() / HANDOFF_DIRNAME
    if root.is_symlink() or not root.is_dir():
        raise WrapperError('Handoff root is missing (create it first): ' + str(root))
    handoff = real_path(value, 'Handoff folder')
    if handoff.parent != root:
        raise WrapperError('Handoff folder must be ' + str(root) + '/<repo>-<task>')
    return handoff


def resolve_extra(value):
    codes = codes_root()
    extra = real_path(value, 'Read-only extra', directory=False) if os.path.isfile(value) \
        else real_path(value, 'Read-only extra')
    if extra == codes or not under(extra, codes):
        raise WrapperError('Read-only extras must be inside (not equal to) ' + str(codes) + ': ' + str(value))
    return extra


def repo_rules_file(state, repo):
    """state/repo-rules/<repo path under codes, '/' -> '__'>.md, if present."""
    key = str(repo.relative_to(codes_root())).replace('/', '__')
    path = state / 'repo-rules' / (key + '.md')
    if path.is_symlink():
        raise WrapperError('Repo rules file must not be a symlink: ' + str(path))
    return path if path.is_file() else None


# ---------------------------------------------------------------- state

def prepare_state(state, hidden=(), skip=()):
    """Create the state folder and default configs; return the protected paths.

    hidden: subfolders hidden inside the sandbox (created here).
    skip: subfolders not scanned (mounted read-only separately).
    """
    if state.is_symlink():
        raise WrapperError('State must be a real directory: ' + str(state))
    state.mkdir(mode=0o700, exist_ok=True)
    fixed_directory(state)
    for name in tuple(hidden) + ('run',):
        (state / name).mkdir(mode=0o700, exist_ok=True)
    # An initially absent default config must not become writable in the sandbox.
    for name in ('config.toml', 'requirements.toml'):
        path = state / name
        if not path.exists() and not path.is_symlink():
            with path.open('x'):
                pass
    roots = [state / name for name in PROTECTED_STATE_TREES
             if (state / name).exists() or (state / name).is_symlink()]
    excluded = set(roots) | {state / name for name in tuple(hidden) + tuple(skip)}
    protected = list(roots)
    for base, dirs, files in os.walk(str(state), followlinks=False):
        parent = Path(base)
        dirs[:] = [name for name in dirs if parent / name not in excluded]
        for name in files:
            if CONFIG_NAME.fullmatch(name):
                protected.append(parent / name)
    for path in protected:
        # Never expose a hidden external file by resolving a configuration link.
        if path.is_symlink() or path.resolve() != path:
            raise WrapperError('Configuration path must be a regular file or directory, not a link: ' + str(path))
    return sorted(set(protected), key=lambda path: (len(path.parts), str(path)))


def write_run_file(state, rules=None, handoff=None):
    """Tell this run's Codex where its repo rules and handoff folder are.

    AGENTS.md says to read $CODEX_HOME/run/current.md first. The file is
    overwritten each run and read-only inside the sandbox.
    """
    text = ('# This run\n\n'
            'Repo rules file: %s\n'
            'Handoff folder: %s\n' % (rules or 'none', handoff or 'none'))
    (state / RUN_FILE).write_text(text)


# ---------------------------------------------------------------- sandbox

class Sandbox:
    """Bubblewrap with an explicit path list. Later entries cover earlier ones.

    Every path appears at its real location; nothing is remapped.
    """

    def __init__(self, home):
        self.mounts = []
        for path in RUNTIME_PATHS:
            if os.path.exists(path):
                self.ro(path)
        self.mounts += ['--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--dir', home]
        self.env = {
            'HOME': home, 'LANG': 'C.UTF-8', 'TMPDIR': '/tmp',
            'PATH': ':'.join(EXTRA_PATH + ('/usr/bin', '/bin')),
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
            'GIT_OPTIONAL_LOCKS': '0',
        }

    def ro(self, path):
        self.mounts += ['--ro-bind', str(path), str(path)]

    def rw(self, path):
        self.mounts += ['--bind', str(path), str(path)]

    def hide(self, path):
        self.mounts += ['--tmpfs', str(path)]

    def command(self, workdir, argv):
        command = [BWRAP, '--die-with-parent', '--new-session', '--unshare-user', '--unshare-pid',
                   '--unshare-ipc', '--unshare-uts', '--cap-drop', 'ALL', '--clearenv']
        command += self.mounts
        for key, value in self.env.items():
            command += ['--setenv', key, value]
        return command + ['--chdir', str(workdir), '--'] + [str(arg) for arg in argv]


def codex_sandbox(home, state, protected, hidden):
    """Runtime, the Codex binary, and one state folder (config read-only, some parts hidden)."""
    sandbox = Sandbox(home)
    for path in CODEX_READ:
        sandbox.ro(path)
    sandbox.rw(state)
    for path in protected:
        sandbox.ro(path)
    for name in hidden:
        sandbox.hide(state / name)
    sandbox.env['CODEX_HOME'] = str(state)
    return sandbox


def preflight_git(cwd, *args):
    """Run git read-only in a sandbox that sees only codes/ (no model)."""
    sandbox = Sandbox('/home/preflight')
    sandbox.ro(codes_root())
    try:
        result = subprocess.run(sandbox.command(cwd, [GIT] + list(args)), capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=300)
    except subprocess.TimeoutExpired:
        raise WrapperError('Git preflight timed out in ' + str(cwd))
    if result.returncode:
        raise WrapperError('Git preflight failed in ' + str(cwd) + ': ' +
                           result.stderr.decode(errors='replace').strip())
    return result.stdout.decode(errors='surrogateescape')


# ---------------------------------------------------------------- worker

class WorkerTarget:
    def __init__(self, worktree, repo, common, handoff, extras, rules):
        self.worktree, self.repo, self.common = worktree, repo, common
        self.handoff, self.extras, self.rules = handoff, extras, rules


def prepare_worker(worktree, handoff, extras):
    """Validate a worker's worktree, handoff folder and read-only extras."""
    codes = codes_root()
    path = real_path(worktree, 'Worktree')
    if not under(path, codes) or path.parent.name != '.worktrees':
        raise WrapperError('Worktree must be <repo>/.worktrees/<task> under ' + str(codes))
    repo = path.parent.parent
    if repo == codes or not under(repo, codes):
        raise WrapperError('Worktree must belong to a repo under ' + str(codes))
    lines = preflight_git(path, 'rev-parse', '--path-format=absolute', '--show-toplevel',
                          '--git-dir', '--git-common-dir').splitlines()
    if len(lines) != 3:
        raise WrapperError('Unexpected git rev-parse output in ' + str(path))
    top, gitdir, common = (Path(line) for line in lines)
    if top != path:
        raise WrapperError('Worktree path must be the top level of the worktree: ' + str(path))
    if common != repo / '.git' or (repo / '.git').is_symlink() or not (repo / '.git').is_dir():
        raise WrapperError('Worktree must belong to the repo that contains it (common Git dir <repo>/.git)')
    if gitdir == common or gitdir.parent != common / 'worktrees':
        raise WrapperError('Not a linked worktree; never pass a main checkout: ' + str(path))
    pointer = path / '.git'
    if pointer.is_symlink() or not pointer.is_file():
        raise WrapperError('Worktree .git must be a regular pointer file: ' + str(pointer))
    return WorkerTarget(path, repo, common, resolve_handoff(handoff),
                        [resolve_extra(extra) for extra in extras],
                        repo_rules_file(WORKER_STATE, repo))


def protected_worktree_paths(worktree):
    # Symlinks are not bound: binding follows them and could expose their target.
    # The post-run snapshot still catches any change to them.
    return [worktree / name for name in WORKTREE_PROTECTED
            if (worktree / name).exists() and not (worktree / name).is_symlink()]


def worker_sandbox(target, protected):
    """Worker paths (DESIGN.md, 'Worker mount order'). target None: read-only mode."""
    sandbox = codex_sandbox('/home/codex', WORKER_STATE, protected, ('task-logs',))
    sandbox.env['TERM'] = 'xterm-256color'
    if target is None:
        sandbox.ro(codes_root())
        return sandbox
    for root in CONDA_ROOTS:
        if root.is_dir():
            sandbox.ro(root)
    for extra in target.extras:
        sandbox.ro(extra)
    sandbox.ro(target.common)
    sandbox.rw(target.worktree)
    for path in protected_worktree_paths(target.worktree):
        sandbox.ro(path)
    sandbox.rw(target.handoff)
    return sandbox


def worker_codex_options(target):
    """Codex's own sandbox inside ours; the handoff folder stays writable for commands."""
    return ['--sandbox', WORKER_INNER_SANDBOX,
            '-c', 'sandbox_workspace_write.writable_roots=' + json.dumps([str(target.handoff)])]


# ---------------------------------------------------------------- snapshot

def _digest(path):
    digest = hashlib.sha256()

    def add(data):
        digest.update(len(data).to_bytes(8, 'big'))
        digest.update(data)

    def visit(current, relative):
        add(relative)
        try:
            metadata = os.lstat(current)
        except FileNotFoundError:
            add(b'missing')
            return
        add(str(metadata.st_mode).encode())
        if stat.S_ISLNK(metadata.st_mode):
            add(os.readlink(current))
        elif stat.S_ISREG(metadata.st_mode):
            content = hashlib.sha256()
            with open(current, 'rb') as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    content.update(chunk)
            add(content.digest())
        elif stat.S_ISDIR(metadata.st_mode):
            for name in sorted(os.listdir(current)):
                visit(os.path.join(current, name), relative + b'/' + name)
        else:
            add(b'special')

    visit(os.fsencode(str(path)), b'')
    return digest.hexdigest()


def snapshot(worktree):
    """Digest of each protected worktree path (missing paths included)."""
    return {name: _digest(worktree / name) for name in WORKTREE_PROTECTED}


def changed_paths(before, after):
    return [name for name in WORKTREE_PROTECTED if before.get(name) != after.get(name)]


# ---------------------------------------------------------------- supervision

def open_log(directory, prefix):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return tempfile.mkstemp(prefix=time.strftime(prefix + '%Y%m%d-%H%M%S-'), suffix='.log',
                            dir=str(directory))


class Supervisor:
    def __init__(self):
        self.interrupted = None
        self.timed_out = False

    def on_signal(self, signum, _frame):
        self.interrupted = signum

    def install(self):
        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(signum, self.on_signal)

    def execute(self, command, timeout, log=None, stdin=subprocess.DEVNULL):
        """Drain output while enforcing a deadline and terminating the process group."""
        self.timed_out = False
        if self.interrupted:
            return 128 + self.interrupted, b''
        captured = bytearray()
        reason = None
        stop_time = None
        deadline = time.monotonic() + timeout
        # Killing bwrap also destroys its PID namespace, including descendants.
        with subprocess.Popen(command, stdin=stdin, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, start_new_session=True) as child:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(child.stdout, selectors.EVENT_READ)
                    while selector.get_map() or child.poll() is None:
                        now = time.monotonic()
                        if reason is None and (self.interrupted or now >= deadline):
                            self.timed_out = not self.interrupted
                            reason = 128 + self.interrupted if self.interrupted else 124
                            stop_time = now
                            self.stop(child, self.interrupted or signal.SIGTERM)
                        if stop_time is not None and now - stop_time >= 5:
                            self.stop(child, signal.SIGKILL)
                        for key, _ in selector.select(0.1):
                            chunk = os.read(key.fd, 65536)
                            if not chunk:
                                selector.unregister(key.fileobj)
                            elif log is None:
                                captured.extend(chunk)
                            else:
                                log.write(chunk)
                                log.flush()
                                try:
                                    sys.stdout.buffer.write(chunk)
                                    sys.stdout.buffer.flush()
                                except BrokenPipeError:
                                    pass  # The private log still retains the output.
                    status = child.wait()
            finally:
                # Also clean up on a log/disk error instead of waiting on a live process.
                self.stop(child, signal.SIGKILL)
                child.wait()
        return reason or (status if status >= 0 else 128 - status), bytes(captured)

    @staticmethod
    def stop(child, signum):
        try:
            os.killpg(child.pid, signum)
        except ProcessLookupError:
            pass
