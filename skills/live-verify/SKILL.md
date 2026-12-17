---
name: live-verify
description: Use when a musectl change must be proven against muse.ai, and before every final release. Needs the owner; can spend quota.
---

# live-verify

**Stop first.** Live runs contact muse.ai with the owner's account. Ask for approval now, name
the commands and whether they spend quota. An approval covers that run only.

1. Pre-flight, free: `git status` clean, `uv sync`, `uv run musectl --version`, and
   `uv run pytest tests/e2e/test_coverage_gate.py tests/docs/test_live_guard.py -q`.
2. Free tests only: `MUSECTL_LIVE=1 uv run pytest -m e2e_free -s`.
3. Full suite, spends quota: `MUSECTL_LIVE=1 uv run pytest -m e2e -s`. `auth login` opens a
   browser and the owner signs in. The suite uses its own temporary `MUSECTL_HOME`.
4. Open the produced files. An exit code alone does not prove an image, a clip or a voice.
5. A failure is measured again only with approval. A prompt is never re-sent automatically.
6. Record every result in `docs/LIVE_VERIFICATION_v<version>.md`, following the previous
   record: environment, summary, what each result cost, and what was not verified. A row not
   run says `Pending` or `Not verified`, never a pass. No account details or local paths.
