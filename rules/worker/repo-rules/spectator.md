# Repo rules: spectator

- When porting a spec routine, port what each step is *for*, not the call
  itself. Check it against the decisions in the design notes the prompt
  provides.
- All checks (beam, CESR current, ...) are done in Python. No spec-side
  checks.
- Hook lists hold only spec actions that do one thing and return (slits,
  `atten`, `closes`). Nothing that waits goes there.
- Toggles live in Python and apply to the whole runner (config, CLI flag,
  API call). Never a spec global, never a field on a point.
- Before proposing a fix, re-read the relevant decisions instead of
  patching the symptom.
- The runtime env is `station_env` in `/nfs/chess/sw/miniforge3_fast/`.
