# Restricted Codex: reviews and tasks

Two noninteractive entry points, for humans and agents alike:

- `codex-review`: read-only review of one repo.
- `codex-task`: one orchestrated coding task in a linked worktree.

Both need Linux Bubblewrap, the native x64 Codex installation and Python 3.9
or newer. They fail rather than run without isolation. The interactive
launcher is described in `LOCKDOWN.md`; the design in
`docs/DESIGN.md` in the codex-orchestration repo; the orchestration workflow in the
Claude skill `orchestrate`.

## Files

| File | Role |
| --- | --- |
| `codex-review`, `review-support.py` | review entry point (bash argument checks) and its Python side |
| `codex-task`, `task-support.py` | task entry point and its Python side |
| `locked-codex.py` | interactive launcher (`LOCKDOWN.md`) |
| `sandbox_lib.py` | shared: install layout, Bubblewrap mounts, path checks, protected config, supervision |
| `testsupport.py`, `test_codex_review.py`, `test_codex_task.py` | tests (fake Codex, real Bubblewrap and Git) |

## Setup

Installed by `install.py site/<machine>.json` from the codex-orchestration
repo. `<install>` below is the site file's `install` path; machine paths are
in `site.json` next to these wrappers.

```bash
export PATH="<install>/.codex/wrappers:$PATH"
```

Two separate state folders, each needing its own login (run these yourself):

| State | Used by | Login |
| --- | --- | --- |
| `<install>/.codex` | `codex-review` | `CODEX_HOME=<install>/.codex <native codex> login` |
| `<install>/state` | `codex-task`, interactive Codex | `python3 <install>/.codex/wrappers/locked-codex.py login` |

The handoff root `codes/.agent-handoff/` must exist.

## Invocation

```bash
codex-review --repo REPO --commit SQUASH_SHA [--handoff DIR] [--timeout S]
codex-review --repo REPO --base main
codex-review --repo REPO --uncommitted
codex-review --repo REPO --check
codex-review --self-test
codex-review --version

codex-task --worktree REPO/.worktrees/TASK --handoff codes/.agent-handoff/REPO-TASK \
           --prompt-file codes/.agent-handoff/REPO-TASK/prompt.md \
           [--read-only PATH ...] [--timeout S]
```

Output is native Codex output, not a stable schema. Native stdout and
stderr are streamed together to stdout and saved to a private log; wrapper
status messages go to stderr. A successful exit is not proof that there
are no findings (review) or that the task is right (task).

## codex-review

- Arguments: duplicates, empty values and conflicting modes are rejected.
  `--check` runs only the Git preflight and says that no review was run.
- Before launch it prints the repo root, branch (or detached), HEAD, scope,
  resolved target, handoff and repo-rules file. Base and commit targets are
  pinned to commit IDs. A base must share a merge base with HEAD.
- A sandboxed fingerprint before and after covers HEAD, branch, index,
  tracked contents and modes, nonignored untracked files, symlink targets
  and initialized submodules. A change marks the review stale. This is a
  before/after check, not a snapshot.
- `--handoff DIR` (under `codes/.agent-handoff/`) is shown read-only at
  its real path, so the reviewer can check the task's "Done when".
- Before each run the wrapper writes `$CODEX_HOME/run/current.md`
  (read-only to Codex), naming the run's repo-rules file and handoff
  folder; `AGENTS.md` tells Codex to read it first.

**Reviewer sees:** the repo (and its common `.git`, if a linked worktree),
read-only; the handoff folder, read-only; its state `<install>/.codex`,
writable, with config files, `AGENTS.md`, `repo-rules/`, `run/` and
`wrappers/` read-only and old `review-logs/` hidden; system runtime trees. Nothing else in `codes/`,
not the worker state, not the host home. Codex also gets
`--sandbox read-only --ask-for-approval never`.

## codex-task

- Prompt file must be `prompt.md` or `prompt-N.md` in the handoff folder;
  the report goes to `report.md` or `report-N.md`. An existing report is
  never overwritten.
- The prompt is sent with `Mode: task` prepended.
- Codex runs as `codex exec --cd WORKTREE --output-last-message REPORT -`.
- After the run: protected worktree paths are compared with their state
  before the run, and `git status` and `git diff --stat` are printed.

**Worker sees:** the worktree (writable) with protected paths read-only
(`.git`, `.envrc`, `.env`, `.vscode/`, `.claude/`, `.githooks/`,
`.pre-commit-config.yaml`, `.mcp.json`, `CLAUDE*.md`, `AGENTS*.md`); the
repo's common `.git` (read-only, so commits fail); the handoff folder
(writable); `--read-only` extras under `codes/`; conda installs
(read-only); its state `software/codex/state` (writable, config,
`AGENTS.md` and `repo-rules/` read-only, `task-logs/` hidden);
its repo-rules file `state/repo-rules/<repo>.md` (named in `run/current.md`;
`run/` read-only). Not the rest of
`codes/`, other worktrees, the main checkout's files, the reviewer state
or the host home. Codex's own sandbox is `workspace-write` with the
handoff folder added as a writable root (`WORKER_INNER_SANDBOX` in
`sandbox_lib.py`).

## Exit statuses

| Status | codex-review | codex-task |
| --- | --- | --- |
| 0 | completed, fingerprint unchanged | completed; report written; protected paths unchanged |
| 2 | invalid arguments, preflight or wrapper error | same |
| 3 | stale or final verification failed | protected path changed, or no report |
| 124 | wrapper deadline expired | same |
| 128+N | interrupted by signal N | same |
| other | Codex's own failure status, preserved | same |

Timeout and interruption terminate the sandbox and its descendants (five
seconds' grace, then SIGKILL). The timeout (1 to 9999999 s, default 1800)
covers preflight, the run and final checks.

## Logs

Mode-0600 logs, kept until you remove them; they can contain repository
content: `software/codex/.codex/review-logs/review-*.log` and
`software/codex/state/task-logs/task-*.log`. The path is printed before
launch.

## Limits

- The network is open (OpenAI authentication and inference). This is
  filesystem isolation, not an egress policy.
- The boundaries apply to processes launched through these wrappers, not
  to a parent agent with its own tools, nor to the unrestricted native
  `codex` (see `LOCKDOWN.md` for the locked launcher).
- Bubblewrap cannot stop the worker *creating* a protected path that did
  not exist; the post-run check reports it (exit 3).

## Tests

No credentials, no model calls:

```bash
cd <install>/.codex/wrappers
python3 -m unittest test_codex_review test_codex_task
# or, before installing, from the repo: cd wrappers && python3 -m unittest ...
```

They use disposable Git repositories, a fake Codex and the real
Bubblewrap sandbox: argument validation, pinned targets, stale detection,
sandbox boundaries for reviewer and worker, protected paths, reports,
timeouts, interruption and descendant cleanup.
