Creating git worktrees is an exception to "write anywhere except `.git/`" (and to tomocupy's "only in `.claude/notes/`") in the repos' CLAUDE.local.md files.

**Allowed:** the `.git/` writes made by
- `git worktree add <repo>/.worktrees/<task> -b codex/<slug>`
- git commands run inside such a worktree
- adding `.worktrees/` to `<repo>/.git/info/exclude`
- squash merges, which still need the user's OK each time

**Not allowed:** removing worktrees or branches. Give the user the path and the branch name; they run `git worktree remove` and `git branch -D`.

**Why:** orchestrating Codex tasks needs one worktree per task (agreed 2026-11-14, see `codes/codex-wrappers-draft/DESIGN.md` and `ORCHESTRATOR.md`).
