---
name: release
description: Use to cut a musectl release or release candidate. Takes the version as argument.
---

# release

`RELEASE.md` is the procedure: follow its numbered checklist. This page adds the order of the
gates. Each gate is a STOP, not a warning. With no version given, run `changelog` and propose
one.

| Order | Gate | Checklist step | Pass |
|---|---|---|---|
| 1 | `changelog` | before 3, which empties `[Unreleased]` | Every user-visible change is listed |
| 2 | `check` | 4 | All green, plus `uv build` |
| 3 | `live-verify` | 5 | Final release: complete `docs/LIVE_VERIFICATION_vX.Y.Z.md`. A candidate is exempt |
| 4 | `doc-review` | before 6, the release commit | No open mismatch |
| 5 | CI on the release branch | 7 | Green on the release commit |
| 6 | Signed annotated tag | 8 | `git cat-file -p vX.Y.Z` shows a signature |
| 7 | **Owner's explicit go-ahead** | 9 | Given now, for this tag. The push cannot be undone |
| 8 | Publish confirmed, merge to `main`, back-merge | 9-11 | PyPI and GitHub show the version |

A request to release is not the go-ahead of gate 7, and not approval to spend quota at gate 3.
