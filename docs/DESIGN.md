# Codex sandbox and agent handoff: design

Status: agreed and implemented 2026-11-14; in use on the farm. Since
2026-12-02 the source lives in the codex-orchestration repo
(`codes/codex-orchestration/`) and is installed per machine with
`install.py site/<machine>.json`. The sections below are the original
design record; where they mention `/codex-state`, `/codex-handoff` or
`/codex-repo-rules.md`, read "Port changes" first.

## Port changes (2026-12-02)

Porting to a Mac (no Bubblewrap; Seatbelt instead) led to two changes on
both platforms:

- **Site file.** All machine paths (install, `codes`, conda roots, Codex
  binary and the folders it needs, extra `PATH`, the launcher to replace,
  Claude config, where the Claude rules go) are in `site/<machine>.json`.
  `install.py` writes it next to the wrappers as `site.json`, read-only
  inside the sandbox, and fills `{{...}}` placeholders in the skill.
- **No remapped paths.** Seatbelt can't mount a file at a made-up path, so
  nothing is remapped on either platform: the reviewer state, handoff
  folder and repo-rules files appear at their real paths. Before each run
  the wrapper writes `$CODEX_HOME/run/current.md` naming the run's
  repo-rules file and handoff folder; `run/` is a protected (read-only)
  state tree, and both `AGENTS.md` files say to read it first. Nothing is
  copied, so nothing accumulates or needs deleting.

Phase 2 (pending): a Seatbelt back end in `sandbox_lib.py` with the same
`ro` / `rw` / `hide` / `command` interface, and Mac tests.

## Roles

| Role | Who | Entry point |
| --- | --- | --- |
| Orchestrator | Claude | Scopes tasks, creates worktrees and handoff folders, writes prompts, reads reports and diffs, squash-merges (with the user's OK each time), runs reviews |
| Worker (task) | Codex | `codex-task --worktree PATH --handoff DIR --prompt-file FILE [--read-only PATH ...] [--timeout S]` (`codex exec`) |
| Worker (interactive) | Codex, driven by the user | `codex --worktree PATH --handoff DIR [--read-only PATH ...]` (locked launcher; `--handoff` required with `--worktree`) |
| Reviewer | Codex | `codex-review --repo MAIN_CHECKOUT --commit SQUASH_SHA [--handoff DIR]` (after the squash merge) |

Worker tasks are small and well scoped by the orchestrator, small enough
that the worker does not need to explain its steps. The orchestrator's
workflow is the Claude skill `orchestrate`
(`/nfs/chess/user/ad785/software/.claude/skills/orchestrate/`; draft in
`codes/test_space/skills/orchestrate/`).

## Sandbox: worker (codex-task and interactive with --worktree)

| Path | Access |
| --- | --- |
| Task worktree (must be a *linked* worktree under `codes/`) | read/write: edit, rename, delete freely |
| In the worktree: `.git` pointer file, `.envrc`, `.vscode/`, `.claude/`, `.githooks/` | read-only |
| The repo's common `.git` (not the rest of the main checkout) | read-only |
| Handoff folder `codes/.agent-handoff/<repo>-<task>/` | read/write |
| `--read-only PATH` extras (repeatable, under `codes/` only; e.g. CHAP and chess-scanparsers checkouts for `PYTHONPATH`) | read-only |
| `state/repo-rules/<repo>.md` for the worktree's repo, mounted at `/codex-repo-rules.md` (absent if the repo has no file) | read-only |
| Rest of `codes/` | hidden |
| `software/codex/lib` | read-only |
| `software/codex/state` (worker state) | read/write; config files (`*.toml`, `rules/`, `AGENTS*.md`, `.env*`, ...) read-only |
| `software/codex/.codex` (reviewer state), `software/codex/bin` | hidden |
| `/nfs/chess/sw/miniforge3_ad785`, `/nfs/chess/sw/miniforge3_fast` (all conda envs) | read-only |
| `/usr /bin /sbin /lib /lib64`, selected `/etc` files | read-only |
| `/tmp`, synthetic HOME, `/proc`, `/dev` | private |
| Network | open (no egress filter) |

- Interactive Codex without `--worktree`: read-only everywhere in `codes/`
  (unchanged from the current launcher).
- Shell execution enabled, inside Bubblewrap only.
- Codex never commits. `git add`/`commit` fail (metadata read-only).
- If Codex's own Landlock sandbox fails inside Bubblewrap, use
  `--sandbox danger-full-access` inside Bubblewrap and rely on the mounts.
  Decide after a real test.
- `locked-codex.py --check` also warns when `bin/codex` is not the locked
  launcher (e.g. after a package upgrade).
- The network is open, so the "never connect to spec or live PVs" rule is
  the only barrier against a worker reaching beamline systems.

## Sandbox: reviewer (codex-review)

- Sees only the reviewed repo (main checkout incl. its `.git`), read-only.
  No longer all of `codes/`.
- `--handoff DIR` (optional, under `codes/.agent-handoff/`): mounted
  read-only at `/codex-handoff/`, so the reviewer can check the task's
  "Done when" and allowed files.
- `.codex/repo-rules/<repo>.md` mounted read-only at
  `/codex-repo-rules.md` (same mechanism as the worker; absent if the repo
  has no file).
- Cleanups may be suggested in a separate last section; never mandated.
- Unverified: whether native `codex review` reads `AGENTS.md` from
  `CODEX_HOME`. If not, run the review through `codex exec` with our own
  prompt instead. Decide in the real test.
- `.codex` config files read-only (same set as the worker); empty
  `config.toml`/`requirements.toml` created first if absent; config
  symlinks refused.
- `/codex-state/review-logs` hidden (tmpfs). Logs are written outside the
  sandbox by `review-support.py`.
- Output stays the native `codex review` output; Claude summarizes it.
- No conda mounts: a review reads code, it doesn't run it (agreed).

## Context passing

### Handoff folder
One per task: `codes/.agent-handoff/<repo>-<task>/`, kept forever as a
record (never deleted by agents). Contains:

- `prompt.md`: the task prompt (orchestrator, or written by the user)
- `report.md`: the worker's report (`codex exec --output-last-message`)
- copies of repo notes, design decisions, etc., only as required, chosen
  by the orchestrator (the worker cannot see `.claude/notes/` or
  `CLAUDE.local.md`; they are untracked and not in the worktree)
- test output and plots from the worker

### Task prompt template (orchestrator → worker)

`codex-task` prepends the line `Mode: task`; the worker uses it to tell
task mode from interactive mode.

```markdown
## Goal
## Context        (files to read first; notes copied into the handoff)
## Constraints    (files the task may touch, env; repo rules arrive via /codex-repo-rules.md)
## How to test    (exact commands, which conda env, PYTHONPATH)
## Done when
```

### Report template (worker → orchestrator/user)

```markdown
## Summary
## Files changed
## Commands and tests run   (with results)
## Open issues and assumptions
Skipped (features, options not built):
Not checked:
Shortcuts (`shortcut:` comments added):
Risks:
```

Plain style: short sentences, no jargon. Interactive sessions end the same
way: Codex writes `report.md` into the handoff folder before finishing.

### Where rules live

| Rules | Location |
| --- | --- |
| General worker rules | `software/codex/state/AGENTS.md` (read-only in the sandbox); draft `worker/AGENTS.md` |
| Per-repo worker rules | `software/codex/state/repo-rules/<repo>.md` (protected tree); the launcher picks the file from the worktree path (`codes/<repo>/.worktrees/<task>`; nested repo paths use `__` for `/`) and mounts it at `/codex-repo-rules.md`. Same for task and interactive mode. Drafts in `worker/repo-rules/` |
| General reviewer rules | `software/codex/.codex/AGENTS.md` (read-only); draft `reviewer/AGENTS.md` |
| Per-repo reviewer rules | `software/codex/.codex/repo-rules/<repo>.md` (protected tree), mounted at `/codex-repo-rules.md`; drafts in `reviewer/repo-rules/` |
| Orchestrator rules | Claude skill `orchestrate` (plus Claude's own CLAUDE.md/rules) |

Nothing is added to the repos themselves.

## Rule sort

### Global (user's Claude rules and memory)

| Rule | Worker | Reviewer |
| --- | --- | --- |
| Explain each step / design before coding | interactive only; tasks are small enough not to need it | |
| Don't assume; ask | interactive: ask. task: safest reading, record it in the report, stop if it matters | |
| Delete/rename only inside the worktree | ✓ (also enforced) | |
| Ask for existing files before writing own inspection | ✓ | |
| Act on what the user has read | interactive | |
| Plots: save and link | ✓ (handoff folder) | |
| Conda: use existing envs; never create/install; give commands for the user | ✓ | flag code/docs that install |
| tomo: prod stays on `miniforge3_fast` `analysis` | ✓ | ✓ |
| Shell setup works in zsh and bash | ✓ | ✓ |
| Same plain report style | ✓ | |

### Workspace (`codes/.claude/rules/`)

| Rule | Worker | Reviewer |
| --- | --- | --- |
| use-checkouts-not-installs | ✓ (`PYTHONPATH` via `--read-only` extras) | flag installs of CHAP/scanparsers |
| no-current-paths | ✓ | flag `current` in paths |
| ask-for-pv-names | ✓ never guess PV names | flag PV names not in a known list |
| test-output-location | → handoff folder | |
| user-runs-spec-commands: never connect to spec | ✓ | |
| spec macros: no redefinition; `rdef` inside `if (!(whatis("name")&02))` | ✓ | ✓ |

### Per repo

| Repo | Rule | Worker | Reviewer | Orchestrator |
| --- | --- | --- | --- | --- |
| ChessAnalysisPipeline | Worker may edit existing files (squash merge + review are the safeguard); "new files only" stays Claude's rule | ✓ | | ✓ |
| ChessAnalysisPipeline | Name the file; never "the YAML" | ✓ | ✓ | ✓ |
| autoalignment | spec only via `dscan`/`d2scan`/`umv`; test against the digital twin | ✓ | ✓ | |
| epics_migration | Podman/Apptainer, no Docker | ✓ | ✓ | |
| fast-scripts | Nothing touches prod `/nfs/chess/user/chess_id3a/fast-scripts` | ✓ | ✓ | |
| spectator | Port what a spec step is for; check `spectator-design.md` decisions | ✓ | ✓ | ✓ copy decisions into handoff |
| spectator | All checks in Python; hooks only one-shot spec actions, never waits | ✓ | ✓ | |
| spectator | Toggles in Python, runner-wide; never a spec global or point field | ✓ | ✓ | |
| spectator | When asked to argue, argue and recommend | interactive | | |
| tomocupy | No tasks without the user's OK | | | ✓ |
| tomviz-chess | Only `chess/`; Tomviz's own files untouched | ✓ | flag changes outside `chess/` | ✓ |
| tomviz-chess | New tomo work here, not in `fast-scripts/data_analysis/tomo` | ✓ | ✓ | ✓ |
| vitalstatistix | YAML rules diagnose; language model only words the sentence; template fallback | ✓ | ✓ | |

## Workflow (orchestrated task)

1. Orchestrator scopes a small task, creates the worktree and handoff
   folder, copies needed notes, writes `prompt.md`.
2. `codex-task` runs it.
3. Orchestrator reads `report.md` and the diff, shows the user.
4. Orchestrator asks the user before each squash merge, then merges.
5. `codex-review --repo MAIN_CHECKOUT --commit SQUASH_SHA`; orchestrator
   summarizes the findings.
6. Orchestrator gives the user the worktree path; the user removes it.
   Handoff folders stay.

## Still to write

- Done: `orchestrate` skill (installed). Drafts: `worker/AGENTS.md`,
  `worker/repo-rules/`, `reviewer/AGENTS.md`, `reviewer/repo-rules/`
- Wrapper changes (`locked-codex.py`, `codex-task`, `codex-review`,
  `review-support.py`) and tests
- Done (drafts): pieces of Ponytail (MIT, github.com/DietrichGebert/ponytail,
  `skills/ponytail/SKILL.md` at commit 96608e0; prompt only, no plugin)
  folded into the workflow instead of a separate skill: worker `AGENTS.md`
  section 4 (before you write, the ladder, change rules, never cut, tests,
  `shortcut:` comments); reviewer `AGENTS.md` section 4 (never-cut and
  completeness as real findings, over-engineering as suggested cleanups);
  orchestrate skill (step 1 questions the request, step 4 lists every place
  the change must reach, step 10 collects shortcuts into `LOG.md`); report
  template gains Skipped / Not checked / Shortcuts / Risks. Levels dropped
  (always "full"); "ultra" questioning is the orchestrator's job.

## Implementation decisions

- **Shared module `sandbox_lib.py`**: Bubblewrap command builder (mount
  list), path validation (under `codes/`, no symlink redirection, linked
  worktree), protected-config list, timeout/signal supervisor (moved from
  `review-support.py`). Used by `locked-codex.py`, `codex-task` and
  `codex-review` (which stays a thin bash entry point).
- **Worker mount order** (later mounts cover earlier ones): runtime ro;
  private `/proc` `/dev` `/tmp` HOME; `lib` ro; `state` rw + config,
  `AGENTS.md`, `repo-rules/` ro; conda installs ro; `--read-only` extras;
  repo `.git` ro; worktree rw; worktree protected paths ro (those that
  exist); handoff rw; repo-rules file ro at `/codex-repo-rules.md`.
- **Preflight** in a short read-only sandbox: worktree real path is
  `codes/<repo>/.worktrees/<task>`, git reports a linked worktree whose
  common dir is `<repo>/.git`; handoff exists under
  `codes/.agent-handoff/`; extras exist under `codes/`.
- **Protected paths that don't exist yet** can't be blocked by Bubblewrap.
  A post-run check fails (status 3) if any protected path in the worktree
  (`.git` file, `.envrc`, `.vscode/`, `.claude/`, `.githooks/`) was created
  or changed. The interactive launcher therefore runs Codex as a child
  process (no `exec`) so it can check at exit.
- **Interactive launcher arguments**: launcher options first, Codex
  options after `--`: `codex --worktree W --handoff H -- --model X`.
- **Shell**: disabled in read-only interactive mode (no `--worktree`);
  enabled in worktree mode and in `codex-task`.
- **codex-task**: prepends `Mode: task`; runs `codex exec --cd <worktree>
  --output-last-message <handoff>/report[-N].md` (`prompt-N.md` →
  `report-N.md`), prompt on stdin; private log in `state/task-logs/`
  (hidden inside the sandbox); prints `git status` and `git diff --stat`
  afterwards. Exit: 0 completed; 2 invalid/preflight; 3 protected path
  changed or no report; 124 timeout; 128+signal; otherwise Codex's status.
- **codex-review**: preflight still mounts `codes/` read-only only to
  resolve `--repo` to its top level (no model); the review sandbox mounts
  only that repo, the optional handoff (ro at `/codex-handoff/`) and the
  repo-rules file.

## Testing plan

- Extend `test_codex_review.py`: worker sees only its worktree, handoff
  and extras; worktree writable; other worktrees, main checkout, metadata
  and protected files hidden or read-only; commits fail; reviewer sees
  only its repo.
- Re-run `codex-review --self-test`, `locked-codex.py --check`, the
  regression tests.
- Real checks: `--version`, then a small real task and review on a
  throwaway repo (flag acceptance, Landlock inside Bubblewrap).
  **Done 2026-11-14** (`codes/test_space/orchestrate-trial`, task
  `20261114-add-median`, Codex 0.169.0): all worker and reviewer flags
  accepted; `workspace-write` works inside Bubblewrap, including the
  handoff folder as a writable root; native `codex review` reads
  `.codex/AGENTS.md` (its first command read `/codex-repo-rules.md` and
  `/codex-handoff/`, review log `review-20261114-142439-rliu4t2z.log`).
  Found and fixed: the squash merge needs the worker's changes committed
  on the `codex/` branch first (skill step 8).
- Claude needs per-call approval to run these outside its own sandbox, or
  user-made `/sandbox` changes.
