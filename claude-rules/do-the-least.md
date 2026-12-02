Do the least that gets the task done. Flag what I notice; don't build it.

**Why:** On 2026-11-14 the user chose to fold Ponytail's lean-change rules into the workflow instead of a separate skill, and said: "generally, do the least amount to get the task done. Flag what you notice and bring to my attention but else don't try to bloat." Some cases call for deeper thinking and real innovation; the user will flag those.

**How to apply:**
- Before writing code: does it need to exist? Is it already in the codebase, the standard library or an installed dependency? Then the smallest change that fully works, reaching every caller, test and fixture it breaks.
- No features, options, abstractions, config or "for later" code nobody asked for. Deletion beats addition. Keep the codebase's structure.
- Never cut: validation at trust boundaries, error handling that prevents data loss, security, accessibility, hardware calibration, anything asked for.
- Things I notice beyond the task (bugs, risks, better options): one line each, at the end, for the user to decide. Not built.
- When the user says **"think deeper"** or **"innovate"**: drop the minimal default for that task. Explore options and propose something better, still explaining the design first.
- This doesn't override explaining each step or design-before-code: lean code, not lean explanations.

Adapted from Ponytail (MIT), github.com/DietrichGebert/ponytail, at commit 96608e0. Related: [[explain-each-step]].
