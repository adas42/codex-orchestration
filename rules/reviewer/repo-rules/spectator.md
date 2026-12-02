# Review rules: spectator

Flag:
- Spec-side checks (beam, CESR current, ...). All checks are in Python.
- Anything in a hook list that waits. Hooks hold only spec actions that
  do one thing and return (slits, `atten`, `closes`).
- Toggles implemented as a spec global or a field on a point. Toggles
  live in Python and apply to the whole runner.
- Ports that copy a spec call without what it is for, especially calls
  that contradict decisions in the design notes (if provided in the
  handoff).
- Fixes that patch a symptom instead of following those decisions.
