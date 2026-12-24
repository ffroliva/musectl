---
name: issue-resolve
description: Use when fixing a bug in musectl, from an assessed issue or a failure whose cause is not yet proven.
---

# issue-resolve: the bug lane

1. **Measure** (only when the explanation involves what muse.ai does): `spike`.
2. **Find the root cause.** Trace the symptom to `<file>:<line>`, then search every caller of
   that code. The fix goes where all of them pass.
3. **Reproduce as a test.** It fails on its assertion, for the reported reason, before the fix.
   A page behaviour is reproduced against the local page in `tests/adapters/`.
4. **Fix** at the root with the smallest change. No unrelated refactoring.
5. **Prove the live behaviour** when the bug is in how muse.ai behaves: add or extend the test
   in `tests/e2e/test_live_commands.py` and use `live-verify`. A local page cannot show that
   muse.ai still behaves like it.
6. `check`, add a line under `[Unreleased]` in `CHANGELOG.md`, then `branch-review` and a pull
   request into `develop`.

Skipping step 1 is stated with its reason. Steps 3 and 4 are never skipped. When the live
proof cannot be run, the pull request says so and references the issue without closing it.
