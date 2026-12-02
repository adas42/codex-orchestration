# Phase 2: Seatbelt back end for the Mac

Handoff for the Claude session doing phase 2 on the Mac. Written
2026-12-02 by the farm session that did phase 1. Read `README.md`, then
`docs/DESIGN.md` ("Port changes" first), then this.

## Goal

The wrappers (`codex-task`, `codex-review`, `locked-codex.py`) run on the
Mac with the same boundaries as on Linux, enforced by Seatbelt
(`/usr/bin/sandbox-exec`) instead of Bubblewrap. No unsandboxed fallback.

**Done when:**
- Mac tests pass (adapted from the Linux ones; Linux tests unchanged and
  still green: the farm runs them before merge).
- `install.py site/mac.json --apply` installs cleanly; `codex-review
  --self-test`, `--version` and `locked-codex.py --check` pass on the Mac.
- A real trial task and review on a throwaway repo in `~/codes`, as done on
  the farm on 2026-11-14 (`docs/DESIGN.md`, testing plan).

## What phase 1 already did

- All machine paths are in `site/<machine>.json`; `site/mac.json` exists.
  `install.py` writes it next to the wrappers as `site.json` and fills
  `{{...}}` placeholders in the skill.
- Nothing is remapped: every path is used at its real location. The
  wrapper writes `$CODEX_HOME/run/current.md` (repo-rules file and handoff
  folder) before each run; `run/` is read-only to Codex. Both `AGENTS.md`
  files read it first. This was done so Seatbelt needs no path remapping.
- `sandbox_lib.Sandbox` has a platform-neutral interface: `ro(path)`,
  `rw(path)`, `hide(path)`, `env` (dict), `command(workdir, argv)`. Later
  calls override earlier ones for the same subtree. The only Bubblewrap
  class is `Sandbox`; `require_runtime()` checks for `/usr/bin/bwrap`.

## Mac facts (user's output, 2026-12-02)

| Item | Value |
| --- | --- |
| OS | macOS 26.6.2 (25G83), arm64 |
| User, home, shell | `amlandas`, `/Users/amlandas`, zsh |
| Claude config | `~/.claude` (`CLAUDE_CONFIG_DIR` unset); `skills/` exists, no `rules/` yet |
| Code | `~/codes`, git clones from GitHub and GitLab; no `/nfs/chess` |
| git / Python | 2.47.0 / `/usr/bin/python3` 3.9.6 (also miniforge's python3 first on PATH) |
| Codex | Homebrew cask 0.172.0: `/opt/homebrew/bin/codex` -> `/opt/homebrew/Caskroom/codex/0.172.0/bin/codex` (farm: 0.169.0) |
| Conda | `/opt/homebrew/Caskroom/miniforge/base` |
| Seatbelt | `/usr/bin/sandbox-exec` present; `SANDBOX-OK`; one sandbox-exec inside another: `NESTED-OK` (with `(allow default)` outer only) |

## Seatbelt back end: intended design

Add a second class (e.g. `SeatbeltSandbox`) with the same interface, chosen
by `sys.platform == 'darwin'`. Keep the Linux class unchanged.

- **Profile:** `(version 1) (deny default)`, then allow what a program
  needs to start and run, then the path list in call order. In SBPL the
  last matching rule wins, so `ro` inside an `rw` subtree is an
  `(allow file-write* ...)` followed by `(deny file-write* (subpath X))`,
  and `hide` is a later `(deny file-read* file-write* (subpath X))`.
- **Runtime allowances to expect** (find the minimal set by testing):
  process fork/exec, signals within the sandbox, `sysctl-read`,
  `mach-lookup` (TLS trust, DNS and others need mach services),
  `ipc-posix-shm`, `network*` (open by design), reads of `/System`,
  `/usr`, `/bin`, `/sbin`, `/private/etc`, `/private/var/db/timezone`,
  `/dev` (writes only `/dev/null`, `/dev/tty`). `/usr/bin/git` and
  `/usr/bin/python3` are xcrun shims: they need the Command Line Tools
  (`/Library/Developer/CommandLineTools`) and the xcode-select link under
  `/private/var/db`. `/opt/homebrew` only via `codex_read` and
  `conda_roots`.
- **Parents of allowed paths:** traversal and `getcwd` need
  `file-read-metadata` on ancestors, but listing a parent must not reveal
  siblings (tests check that `os.listdir(codes)` shows only the allowed
  entries). Allow metadata on ancestors, deny `file-read-data` on them.
- **HOME and TMPDIR:** Seatbelt can't create `/home/codex`. Use real
  folders the sandbox may write, e.g. `<state>/home` and a fresh per-run
  temp folder; set `HOME` and `TMPDIR` to them.
- **Environment and working directory:** `sandbox-exec` does not clear the
  environment or change directory. Keep `command()` returning a full argv,
  e.g. `sandbox-exec -p <profile> /usr/bin/env -i K=V ... /bin/sh -c 'cd
  "$1" && shift && exec "$@"' sh <workdir> <argv...>`, and keep callers
  passing `env={}`.
- **Process cleanup:** no PID namespace and no `--die-with-parent`. The
  supervisor already starts a new session and kills the process group; a
  process that calls `setsid` itself can survive a timeout. Document it as
  a known limit in `LOCKDOWN.md`.
- **`require_runtime()`:** check `/usr/bin/sandbox-exec` on macOS.
- **Codex's own sandbox inside ours:** `WORKER_INNER_SANDBOX` is
  `workspace-write` (Codex uses Seatbelt itself). `NESTED-OK` was only with
  a permissive outer profile; test with the real one. If nesting fails, use
  `danger-full-access` on the Mac and rely on our profile.

## Tests

- The Linux probes use `os.statvfs(...).f_flag & ST_RDONLY` to mean
  read-only. Under Seatbelt the filesystem isn't read-only; use write
  attempts (`can_write` in `testsupport.PROBE_HELPERS`) instead. The same
  applies to the `--check` scripts in `locked-codex.py` and the bash
  self-test in `review-support.py`.
- "Hidden" means "doesn't exist" under Bubblewrap; under Seatbelt it means
  "can't stat or read". `os.path.exists` returns False for a path whose
  metadata read is denied, so most probes hold if metadata is denied too.
- Timeout and signal tests check that descendants stop (heartbeat file);
  expect them to hold for the process group.

## Decisions to take with the user

1. **Locked launcher on the Mac.** `site/mac.json` has `"launcher": null`.
   Replacing `/opt/homebrew/bin/codex` would be undone by `brew upgrade`.
   Options: a `codex` earlier on PATH (e.g. `~/.local/bin`), or none.
2. **Codex 0.172.0 flags:** recheck that `--sandbox`, `--ask-for-approval`
   before `exec`/`review`, `-c sandbox_workspace_write.writable_roots=[...]`
   and `--disable shell_tool` are still accepted.
3. **Install path** `~/software/codex` (chosen to mirror the farm) is a
   proposal; change `site/mac.json` if the user prefers another.

## Suggested order

1. Branch `mac-seatbelt`. Build `SeatbeltSandbox` with a minimal profile;
   get `preflight_git` (git in a sandbox seeing only `~/codes`) working.
2. `codex-review --version`, then `--self-test`, then the review tests.
3. Worker: `codex-task` and `locked-codex.py` tests.
4. Install, logins (both state folders), real trial task and review.
5. Ask the farm (user or farm Claude) to run the Linux tests on the branch
   before merging.

## How to work with this user

The user's global rules may not be loaded on the Mac; these matter most:
- Explain each step before each tool call; explain a design and wait for
  "go ahead" before writing code.
- Don't assume what an ambiguous reference means; ask.
- Never delete anything (including temp and scratch); list paths for the
  user. Code may clean up its own temp folders.
- Commit only when asked; commits carry the user's identity only, no
  Claude or Co-Authored-By lines. Push only when asked.
- Do the least that gets the task done; flag extras in one line each.
