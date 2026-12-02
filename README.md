# codex-orchestration

Claude as orchestrator, Codex as sandboxed worker and reviewer. Claude
scopes small coding tasks, a Codex worker edits files in its own git
worktree (never commits), Claude squash-merges with the user's OK, and a
Codex reviewer reviews the squash commit. Design and history:
`docs/DESIGN.md`.

## Layout

| Path | Content |
| --- | --- |
| `wrappers/` | `codex-task`, `codex-review`, `locked-codex.py`, shared `sandbox_lib.py`, tests |
| `rules/worker/`, `rules/reviewer/` | Codex `AGENTS.md` and per-repo `repo-rules/` |
| `skill/orchestrate/` | the Claude skill (paths filled in at install) |
| `claude-rules/` | Claude rules: `do-the-least.md`, `git-worktrees.md` |
| `site/` | one JSON file per machine: every machine-specific path |
| `docs/` | `DESIGN.md`, `WRAPPERS.md` (installed as the wrappers' README), `LOCKDOWN.md` |
| `install.py` | installs one site |

## Install on a machine

```bash
./install.py site/<machine>.json                  # plan only
./install.py site/<machine>.json --apply          # copy new files; refuses changed ones
./install.py site/<machine>.json --apply --force  # also replace changed ones (old kept as .bak-<time>)
```

Then, once per machine: add `@rules/do-the-least.md` to the Claude
`CLAUDE.md`, log in to both Codex state folders (`docs/WRAPPERS.md`, Setup),
run the tests and checks (`docs/WRAPPERS.md`, `docs/LOCKDOWN.md`).

| Site | Platform | Status |
| --- | --- | --- |
| `site/linux-chess.json` | CHESS farm, Linux, Bubblewrap | in use |
| `site/mac.json` | MacBook, macOS, Seatbelt | phase 2 pending: Seatbelt back end and Mac tests |

Ponytail-derived parts (worker and reviewer `AGENTS.md` section 4, skill
step 1, `do-the-least.md`) are adapted from Ponytail (MIT),
github.com/DietrichGebert/ponytail, commit 96608e0.
