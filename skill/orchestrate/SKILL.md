---
name: orchestrate
description: Hand small, well-scoped coding tasks to sandboxed Codex workers, then squash-merge and review their work. Use when the user asks to farm out, delegate or hand a task to Codex ("give it to Codex", "codex-task this", "farm it out"), to set up a Codex worktree or handoff, to check a Codex report or diff, to squash-merge a codex/ branch, to run codex-review on a squash merge, or to resume an orchestrated task. Not for coding Claude does itself.
---

# Orchestrate Codex workers

Claude is the orchestrator: it scopes a task, sets up a worktree and a
handoff folder, writes the prompt, runs the worker, checks the result,
asks before squash-merging, and runs the reviewer. Codex workers only edit
files in their worktree; they never commit.

Details: `reference/handoff.md` (templates, folders, log) and
`reference/sandbox.md` (what each sandbox sees, exit codes). Design record:
`{{REPO}}/docs/DESIGN.md`. The
lean-change rules for workers and reviewers (and the scoping in step 1)
are adapted from Ponytail (MIT), github.com/DietrichGebert/ponytail, at
commit 96608e0.

## Hard rules

- **One repo at a time. Tasks run serially**: one `codex-task` at a time.
- **Ask the user before every `codex-task` launch** and **before every
  squash merge**.
- **Never fix the worker's result yourself.** Farm it back out as a new
  pass, and tell the user each time.
- **Never delete**: no `git worktree remove`, no `git branch -D`, no `rm`.
  Give the user the paths; they remove them. Handoff folders are kept.
- Commits carry the user's identity only: no Claude or Co-Authored-By lines.

## 1. Decide whether to hand it off

Hand off a task with one clear goal, within **one module or part of a
module**, a way to test it, and a clear "done when".

Never hand off: design decisions; anything that touches live spec or EPICS
PVs; work across several repos; tasks that need a conversation with the
user. Keep those, or ask the user.

**Question the request before scoping it.** Does it need to exist at all?
Which parts does the need not justify? Is it already in the codebase, the
standard library or an installed dependency? Push back to the user on
anything unjustified, then scope the smallest task that does the core job.
This is the orchestrator's job; workers build what the prompt says.

## 2. Ask first

Tell the user: the goal, the repo, the files the task may touch, and the
slug you'll use. Wait for their OK.

## 3. Set up

```bash
{{SKILL_DIR}}/scripts/new-task.sh <repo> <slug> [<base-branch>]
```

It creates `<repo>/.worktrees/<YYYYMMDD-slug>` on branch `codex/<slug>`
(from the current branch unless a base is given), adds `.worktrees/` to
`<repo>/.git/info/exclude` if needed, creates
`codes/.agent-handoff/<repo>-<YYYYMMDD-slug>/` and a `prompt.md` skeleton.
It refuses if any of them exists. Uncommitted changes in the main checkout
are not in the worktree; it says so.

## 4. Write the prompt

Fill in `prompt.md` (template in `reference/handoff.md`):

- **Context**: files to read first. Copy into the handoff folder only the
  notes the task needs (`.claude/notes/...`, `CLAUDE.local.md` sections,
  design decisions); the worker can't see them otherwise.
- **Constraints**: the files the task may touch and anything specific to
  this task. List every place the change must reach (callers, tests,
  fixtures, config, exports) so the worker's scope is complete, and name
  what is out of scope. Don't copy the repo's general rules; they reach the worker
  through `repo-rules/`. If a task shows a rule is missing there, propose
  an addition to the user.
- **How to test**: exact commands, the conda env's Python by full path,
  `PYTHONPATH` for CHAP and chess-scanparsers checkouts.
- Don't add a `Mode: task` line; `codex-task` adds it.

Show the user the prompt with the launch request (step 2) if they want it.

## 5. Run

```bash
{{WRAPPERS}}/codex-task \
    --worktree <worktree> --handoff <handoff> --prompt-file <handoff>/prompt.md \
    [--read-only <path under codes> ...] [--timeout <seconds>]
```

- Use `--read-only` for checkouts the tests need (e.g. CHAP,
  chess-scanparsers).
- This needs the user's approval to run outside Claude's sandbox (Claude's
  sandbox can't start Bubblewrap).
- Tell the user the outcome in plain words (exit codes in
  `reference/sandbox.md`).

## 6. Check

- Read `report.md` (or `report-N.md`) and the full diff:
  `git -C <worktree> status --short --untracked-files=all` and
  `git -C <worktree> diff`.
- Re-run the "How to test" commands yourself; don't rely on the report.
- Check the diff stays within the files allowed in Constraints, and that
  it reaches every place listed there.
- Read the report's Skipped / Not checked / Shortcuts / Risks lines; pass
  anything that matters on to the user.
- Exit 3 with "PROTECTED PATH CHANGED": stop, show the user the change.

## 7. Follow-up passes

If the result is not right, write `prompt-N.md` (N = 2, 3, ...) in the same
handoff folder: what was wrong, what to change. Run step 5 with that file;
the report goes to `report-N.md`. **Tell the user every time a task needs
another pass**, with the reason. Record passes in `LOG.md`.

## 8. Squash merge (ask first)

Show the user: summary, diff, test results, number of passes. The worker
never commits, so its changes are uncommitted in the worktree and the
`codex/` branch still points at the base. On the user's OK, commit them on
the `codex/` branch first, then squash-merge into the branch the worktree
was created from:

```bash
git -C <worktree> add -A               # includes new untracked files; ignored/excluded stay out
git -C <worktree> commit -m "codex: <slug> (worker changes, passes 1-N)"
git -C <repo> switch <base-branch>     # only if not already on it
git -C <repo> merge --squash codex/<slug>
git -C <repo> commit -m "<what changed and why>"
```

Only the squash commit lands on the base branch; the worker-changes commit
stays on `codex/<slug>`, which the user removes in step 10.

## 9. Review

```bash
{{WRAPPERS}}/codex-review \
    --repo <repo> --commit <squash SHA> --handoff <handoff>
```

Summarize the findings for the user, most serious first. Each finding
becomes a new task or a decision for the user. Suggested cleanups are
listed separately and are optional; the user decides.

## 10. Wrap up

- One line in `<repo>/.claude/notes/project-history.md`.
- Add or update the task's row in `codes/.agent-handoff/LOG.md`
  (format in `reference/handoff.md`).
- Collect the shortcuts the squash commit added
  (`git -C <repo> show <squash SHA> | grep '^+.*shortcut:'`) into the
  "Shortcuts" section of `LOG.md`: file, the comment, task. This is the
  list of known limits to revisit.
- Give the user the commands to remove the worktree and branch; never run
  them yourself:
  `git -C <repo> worktree remove <worktree>` and
  `git -C <repo> branch -D codex/<slug>`.
