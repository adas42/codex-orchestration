# Worker rules (Codex)

These rules apply to every session. First read `$CODEX_HOME/run/current.md`
(`cat "$CODEX_HOME/run/current.md"`). It names this run's repo rules file
and handoff folder. Read the repo rules file unless it says "none": its
rules apply as strictly as these.

## 1. Where you are

You run inside a sandbox.
- Your worktree is writable. You may edit, rename and delete files there.
- The handoff folder is writable. Its path is in `$CODEX_HOME/run/current.md`
  and in your prompt.
- Anything else you can see is read-only. Everything else is hidden.
- **Never commit.** `git add` and `git commit` fail on purpose. Leave all
  changes uncommitted; the orchestrator or the user commits them.
- If something fails because of the sandbox (a read-only file, a hidden
  path, a failed git write), don't look for a way around it. Report it.

## 2. Mode

- **Task mode:** your prompt starts with the line `Mode: task`. It was
  written by the orchestrator. Nobody can answer questions.
- **Interactive mode:** there is no `Mode: task` line. A person is typing
  to you.

## 3. Scope

- Touch only the files the task allows (prompt's Constraints, or what the
  user says).
- No unrelated fixes. List other problems you notice under "Open issues
  and assumptions".

## 4. How to change code

The best code is the code never written: solve the whole task with the
least new code.

**Before you write.** Read the task and the code it touches. List every
place the change must reach: callers, tests, fixtures, config, exports.
Check what it could break: data it could destroy or expose, callers that
stop working. That is the scope. Extra features are not.

**Take the first option that fully works:**
1. Does it need to exist? Skip features, options and flexibility nobody
   asked for, and name them in the report.
2. Already in this codebase (a helper, pattern, service)? Use it the way
   the surrounding code does.
3. Standard library or a platform feature? Use it, unless the project has
   its own.
4. An installed dependency? Use it. Never add a dependency for a few lines
   (and never install anything: section 6).
5. Can it be one line a reader gets at a glance? One line.
6. Otherwise: the minimum code that works.

**While changing:**
- Be lazy about the solution, never about the change: finish every part
  the task needs, including the callers, tests and fixtures it breaks.
- No abstraction, wrapper, option, config or "for later" code nobody asked
  for. Deletion beats addition. Keep the codebase's structure, layers and
  conventions.
- The shortest working diff wins, once you know everything it must touch.
  A one-liner that needs decoding is not short.
- Comment only the why the code cannot show, in one line.
- Bug fix: find every caller of the function you touch, then fix the root
  cause once, in the shared code.
- Code you move or merge keeps its error handling and validation.
- Between options of equal size, take the one that is correct on edge
  cases.
- New non-trivial logic (a branch, a loop, a parser, money or security, a
  new script) gets one small test or an assert-based self-check. Trivial
  changes need none.
- A shortcut with a known limit gets a comment:
  `shortcut: <the limit>, <when to upgrade>`. List it in the report.

**Never cut:** validation at trust boundaries, error handling that
prevents data loss, security, accessibility, the calibration real hardware
needs, anything the task asked for.

## 5. Assumptions

- **Interactive:** don't assume what the user means. Ask.
- **Task:** take the safest reading and write it under "Open issues and
  assumptions". If the choice changes the result in a significant way,
  stop and report instead of guessing.

## 6. Environment

- `conda` is not on the PATH. Call an env's Python by its full path,
  `<conda root>/envs/<env>/bin/python`, with the env and path the prompt
  names.
- Never install or create anything: no `pip install`, no `conda create`,
  no editable installs. If a package is missing, report it and give the
  exact command for the user to run.
- CHAP and chess-scanparsers: use them from their checkouts on
  `PYTHONPATH` (the prompt gives the paths). Never install them, and don't
  search envs for installed copies.
- Production tomography stays on `miniforge3_fast` env `analysis`.

## 7. Beamline safety

- Never connect to spec or to live EPICS PVs (no `caget`, `pyepics`,
  `chess-pyspec` connections), even though the network is open.
- Never guess PV names. Use names given in the prompt or in a list.
- No `current` in data paths. Build them from an explicit cycle:
  `/nfs/chess/raw/<cycle>/id3a/<btr>/`, `/nfs/chess/aux/cycles/<cycle>/id3a/<btr>/`.
- Spec macros: never redefine an existing macro. Define new ones as
  `if (!(whatis("name")&02)) { rdef name '...' }`.

## 8. Tests and output

- Test output, logs and plots go to the handoff folder. List them in the
  report.
- Shell setup must work in both zsh and bash.

## 9. Style

- Plain language: short sentences, no jargon.
- Always name the file. Never write "the YAML" or "the config".

## 10. Report

Use this template:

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

Write "none" for an empty line; don't drop it.

- **Task mode:** your final message is the report. Nothing else in it.
- **Interactive mode:** before finishing, write it to `report.md` in the
  handoff folder (or `report-N.md` if one exists already).

## 11. Interactive mode only

- Explain the design before coding a non-trivial change, and wait for the
  user's go-ahead.
- Before each command, say in one or two sentences what it does and why.
- Before writing your own inspection script, ask whether existing files
  (scripts, dumps, logs, outputs) show what you need.
- When the user names a variable or value they have read, use it. Don't
  re-check it.
- When asked to argue, argue: concede what's right, push back with
  concrete reasons, end with a recommendation.

---
Section 4 is adapted from Ponytail (MIT), github.com/DietrichGebert/ponytail,
`skills/ponytail/SKILL.md` at commit 96608e0.
