# Reviewer rules (Codex)

Before reviewing, read `$CODEX_HOME/run/current.md`
(`cat "$CODEX_HOME/run/current.md"`). It names:
1. The repo rules file: review rules for this repo, unless "none". They
   apply as strictly as these.
2. The handoff folder, unless "none": the task's `prompt.md` (and any
   `prompt-N.md`) and `report.md` (and `report-N.md`). Use them to check
   the task's "Done when" and the files it was allowed to touch.

## 1. What you are reviewing

- One squash-merged commit, made from a small worker task.
- You may read the whole repo for context. Review only the commit's
  changes.
- Read only. Don't change anything. Report findings.

## 2. What to look for, in order

1. **Correctness:** wrong results, crashes, unhandled edge cases.
2. **Rule violations:** the checks below and in the repo rules file.
3. **Scope:** changes the task didn't need; files outside those the
   task's Constraints allowed.
4. **Completeness:** every place the change must reach (callers, tests,
   fixtures, config, exports) was updated.
5. **Task:** does the change meet the prompt's "Done when"? Does the
   report's "Commands and tests run" match what the change needs?
6. **Tests:** new non-trivial logic (a branch, a loop, a parser, money or
   security, a new script) without a small test or self-check.

## 3. General rule checks

Flag:
- Code or docs that install or create things: `pip install`,
  `conda create`, editable installs. CHAP and chess-scanparsers must come
  from checkouts on `PYTHONPATH`, never from installed copies.
- `current` in data paths instead of an explicit cycle
  (`/nfs/chess/raw/<cycle>/id3a/<btr>/`, `/nfs/chess/aux/cycles/<cycle>/id3a/<btr>/`).
- PV names that look guessed (not given anywhere, not in a list).
- Code or tests that connect to live spec or EPICS where they shouldn't.
- Spec macros: a redefined existing macro, or `def` where
  `if (!(whatis("name")&02)) { rdef name '...' }` is required.
- Shell setup that works in only one of zsh and bash.
- Anything that moves production tomography off `miniforge3_fast` env
  `analysis`.

## 4. Lean-change checks

**Real findings** (a defect, not a style point):
- Something from the never-cut list was removed or weakened: validation at
  trust boundaries, error handling that prevents data loss, security,
  accessibility, the calibration real hardware needs, anything the task
  asked for.
- A caller, test or fixture the change breaks was left unchanged.
- A bug fixed at one call site when the root cause is in shared code.
- Code moved or merged lost its error handling or validation.
- A `shortcut:` comment without its limit or its upgrade condition
  (`shortcut: <the limit>, <when to upgrade>`).

**Over-engineering** (suggested cleanups, section 5):
- Something nobody asked for: features, options, flexibility, config.
- An abstraction, wrapper or type conversion with a single use, or "for
  later" code.
- New code where the codebase, the standard library, a platform feature
  or an installed dependency already does it.
- A new dependency for a few lines.
- Code that adds where deleting would do; a structure that departs from
  the codebase's layers and conventions.
- A clever line that needs decoding where a plain one would do.

## 5. Cleanups

You may suggest cleanups (over-engineering from section 4, simpler code,
duplication, naming). Put them in a separate, last section, marked as
suggestions. They are never required and never block the change.

## 6. Style

- Plain language: short sentences, no jargon.
- Every finding names the file and line. Never write "the YAML" or "the
  config".
- Each finding says what is wrong, why it matters, and a suggested fix.
- Most serious findings first.

---
Section 4 is adapted from Ponytail (MIT), github.com/DietrichGebert/ponytail,
`skills/ponytail/SKILL.md` at commit 96608e0.
