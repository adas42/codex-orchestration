# Sandboxes and exit codes

Wrappers: `{{WRAPPERS}}/`. Install: `{{INSTALL}}`.
Full design: `{{REPO}}/docs/DESIGN.md`.

Every path appears at its real location. Before each run the wrapper writes
`$CODEX_HOME/run/current.md` (read-only to Codex), naming that run's
repo-rules file and handoff folder; both `AGENTS.md` files tell Codex to
read it first.

## Worker (`codex-task`; interactive `codex --worktree W --handoff H`)

| Path | Access |
| --- | --- |
| task worktree | read/write (edit, rename, delete) |
| protected worktree files: `.git`, `.envrc`, `.env`, `.vscode/`, `.claude/`, `.githooks/`, `.pre-commit-config.yaml`, `.mcp.json`, `CLAUDE*.md`, `AGENTS*.md` | read-only; a change gives exit 3 |
| repo's common `.git` | read-only (so `git commit` fails) |
| handoff folder | read/write |
| `--read-only` extras under `codes/` | read-only |
| rest of `codes/`, other worktrees, the main checkout's files | hidden |
| conda installs (from the site file) | read-only |
| worker state `{{INSTALL}}/state` | read/write; `AGENTS.md`, config, `repo-rules/`, `run/` read-only; `task-logs/` hidden |
| reviewer state, host home | hidden |
| network | open |

Interactive Codex without `--worktree`: all of `codes/` read-only, shell
disabled.

## Reviewer (`codex-review`)

| Path | Access |
| --- | --- |
| the reviewed repo (and its common `.git`) | read-only |
| `--handoff` folder | read-only |
| reviewer state `{{INSTALL}}/.codex` | read/write; config, `AGENTS.md`, `repo-rules/`, `run/`, wrappers read-only; old `review-logs/` hidden |
| everything else in `codes/`, worker state, host home | hidden |

## Exit codes

| Code | codex-task | codex-review |
| --- | --- | --- |
| 0 | completed; read the report and diff | completed, fingerprint unchanged; read the findings |
| 2 | bad arguments or preflight failed; nothing ran | same |
| 3 | protected path changed, or no report written | repo changed during review (stale) or final check failed |
| 124 | timed out | timed out |
| 128+N | interrupted by signal N | same |
| other | Codex's own failure status | same |

Logs (mode 0600): `{{INSTALL}}/state/task-logs/`,
`{{INSTALL}}/.codex/review-logs/`.
