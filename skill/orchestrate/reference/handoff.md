# Handoff: folders, templates, log

## Names

| Item | Value |
| --- | --- |
| Task name | `YYYYMMDD-<slug>` (slug: lowercase letters, digits, `-`) |
| Branch | `codex/<slug>` |
| Worktree | `<repo>/.worktrees/<task>` |
| Handoff folder | `codes/.agent-handoff/<repo>-<task>/` (nested repo paths: `/` becomes `__`) |

## Handoff folder contents

| File | Written by |
| --- | --- |
| `prompt.md`, `prompt-N.md` | orchestrator (skeleton from `new-task.sh`) |
| `report.md`, `report-N.md` | worker (`codex-task` passes `--output-last-message`); interactive sessions write it themselves |
| copied notes, decisions | orchestrator, only as the task needs |
| test output, logs, plots | worker |

Handoff folders are kept forever as a record.

## Prompt template

```markdown
## Goal

## Context
Files to read first:
Notes copied into this folder:

## Constraints
Files this task may touch:
Environment (conda env Python by full path, PYTHONPATH):

## How to test

## Done when
```

`codex-task` prepends `Mode: task`. Repo rules reach the worker through
the repo-rules file named in `$CODEX_HOME/run/current.md`; don't copy them.

## Report template (worker)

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

"none" for an empty line; the worker doesn't drop lines.

## LOG.md

`codes/.agent-handoff/LOG.md`, one row per task. Create it with the header
if it doesn't exist.

```markdown
| Date | Repo | Task | Passes | Models (per pass) | Outcome | Review findings |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-11-14 | spectator | 20261114-hold-timeout | 2 | default, default | merged | 1 minor |
```

Outcome: merged / abandoned / handed to user. "default" means the model
from Codex's `config.toml`; name it if a pass used another one.

Below the table, a "Shortcuts" section lists every `shortcut:` comment a
merged task added: the known limits to revisit.

```markdown
## Shortcuts

| Date | Repo | Task | File | Comment |
| --- | --- | --- | --- | --- |
```
