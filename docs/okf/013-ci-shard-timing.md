---
type: Observation
title: "OKF-013: CI shard timing"
description: "Measured time of each runner system in one musectl CI run: queueing for macOS runners, not the tests, set the length of the run."
tags: [ci, testing]
verified:
  - { by: "process:ci-run", at: 2026-12-26 }
---

# OKF-013: CI shard timing

**Status:** Verified
**Date:** 2026-12-26
**Method:** the job start and end times that GitHub reports for
[CI run 51966886795](https://github.com/ffroliva/musectl/actions/runs/51966886795), a push to
`develop`. Skipped jobs, the required check and the SonarQube Cloud job are left out.

## Finding

| Runner system | Jobs | Longest finished job | Last job ended after | Cancelled |
|---|---|---|---|---|
| Ubuntu | 16 | 60 s | 159 s | 0 |
| Windows | 14 | 112 s | 116 s | 0 |
| macOS | 14 | 116 s | 1577 s | 3 |

Every macOS job that finished ran for less than two minutes. The run took 26 minutes because
those jobs waited for a runner, and three of them were cancelled without one. The Ubuntu and
Windows jobs all ended within three minutes of the start.

## Consequences

- A push to `develop` and a pull request use no macOS runner. macOS is checked on a push to
  `main`, on the weekly schedule and by hand.
- The slices of a shard are balanced by measured test time (`scripts/ci/shard_times.py`), and a
  weekly workflow opens a pull request when new times narrow the gap between slices.
- The length of a run with these changes is unknown until one is measured on GitHub.
