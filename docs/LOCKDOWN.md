# Locked interactive Codex

`locked-codex.py` runs the whole Codex CLI inside Bubblewrap. Failure to
set up the sandbox aborts; there is no unsandboxed fallback. No sudo and no
shell startup changes are needed.

## Modes

| Mode | Command | Codex sees |
| --- | --- | --- |
| Read-only | `codex [Codex arguments]` | all of `codes/` read-only; shell execution disabled (`--disable shell_tool`) |
| Worktree | `codex --worktree W --handoff H [--read-only PATH ...] [-- Codex arguments]` | the same mounts as a `codex-task` worker (README.md); shell enabled inside the sandbox |

- Launcher options come first; Codex options go after `--`.
- `--worktree` must be a linked worktree at `codes/<repo>/.worktrees/<task>`
  and requires `--handoff` (under `codes/.agent-handoff/`).
- In worktree mode Codex runs as a child process. At exit the launcher
  compares the protected worktree paths with their state at start and
  exits 3 if any changed; it notes when no `report*.md` was written.

`<install>` is the `install` path in `site.json` next to the wrappers. The
entry point that `--install-launcher` replaces is the site's `launcher`; a
site without one (the Mac, for now) has no locked `codex` command, only
`locked-codex.py` called directly.

## Check and install

```bash
python3 <install>/.codex/wrappers/locked-codex.py --check
python3 <install>/.codex/wrappers/locked-codex.py --worktree W --handoff H --check
python3 <install>/.codex/wrappers/locked-codex.py --version
```

`--check` inspects mount flags and visible paths from inside the sandbox,
without reading credentials, changing source or calling a model. It warns
if `bin/codex` is not the locked launcher.

After the checks pass, make the locked launcher the normal entry point
(the previous one is kept as `bin/codex.before-lockdown`):

```bash
python3 <install>/.codex/wrappers/locked-codex.py --install-launcher
<install>/bin/codex --check
```

The installer refuses to overwrite an existing backup or staged file.
Package upgrades can replace `bin/codex`; `--check` warns when that has
happened. The native binary and the saved original entry point remain
callable by the account owner.

## Host access

| Path | Read-only mode | Worktree mode |
| --- | --- | --- |
| `codes/` | read-only | hidden, except the worktree (writable), its repo's `.git` (read-only), the handoff folder (writable) and `--read-only` extras |
| Codex binary folders (`codex_read` in `site.json`) | read-only | read-only |
| `<install>/state` | writable; config, `AGENTS.md`, `repo-rules/`, `run/` read-only; `task-logs/` hidden | same |
| `<install>/.codex` (reviewer state), `<install>/bin/` | hidden | hidden |
| conda installs | not mounted | read-only |
| `/usr /bin /sbin /lib /lib64`, selected `/etc` files | read-only | read-only |
| `/tmp`, HOME, `/proc`, `/dev` | private | private |
| Network | shared with the host | shared with the host |

The caller's HOME, CODEX_HOME, PATH, environment and shell configuration
are not inherited. State is always `software/codex/state`. Empty
`config.toml` and `requirements.toml` are created there if absent, so they
are never writable inside the sandbox. Login, if needed: invoke the
launcher with `login`.

## Protected configuration

Read-only inside the sandbox: the state's `config/`, `rules/` and
`repo-rules/` trees, and any file there named `*.toml`, `*.rules`,
`config*/settings*/requirements*.json`, `AGENTS.md`, `AGENTS.override.md`
or `.env*`. A configuration symlink makes startup fail. A matching file
created during a session is protected from the next launch on; put durable
policy in the protected trees.

## Limits

The boundary applies to everything inside the CLI, including native tools
and subprocesses. It does not control a remote service's own access, a
process already running outside the sandbox, or a person launching the
unrestricted native CLI. The account owner can edit the launcher outside
the sandbox: this is process isolation, not an administrator-owned policy.
