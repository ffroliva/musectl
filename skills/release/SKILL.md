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
| 2 | Published descriptions | 4 | They match every changed claim, or no claim changed |
| 3 | `check` | 5 | All green, plus `uv build` |
| 4 | `live-verify` | 6 | Final release: complete `docs/LIVE_VERIFICATION_vX.Y.Z.md`. A candidate is exempt |
| 5 | `doc-review` | before 7, the release commit | No open mismatch |
| 6 | CI on the release branch | 8 | Green on the release commit |
| 7 | Signed annotated tag | 9 | `git cat-file -p vX.Y.Z` shows a signature |
| 8 | **Owner's explicit go-ahead** | 10 | Given now, for this tag. The push cannot be undone |
| 9 | Publish confirmed, merge to `main`, back-merge | 10-12 | PyPI and GitHub show the version |

A request to release is not the go-ahead of gate 8, and not approval to spend quota at gate 4.
