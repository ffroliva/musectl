---
type: Observation
title: "OKF-013: CI shard timing"
description: "Measured time of each runner system in one musectl CI run: queueing for macOS runners, not the tests, set the length of the run."
tags: [ci, testing]
verified:
  - { by: "process:ci-run", at: 2026-12-26 }
  - { by: "process:ci-run", at: 2026-12-27 }
---

# OKF-013: CI shard timing

**Status:** Verified
**Date:** 2026-12-26, 2026-12-27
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

## After the change

[CI run 52187094467](https://github.com/ffroliva/musectl/actions/runs/52187094467), a pull request
run without macOS jobs. Every job that ran succeeded. Times count from the creation of the run.

| Runner system | Jobs | Longest job | Last job ended after |
|---|---|---|---|
| Ubuntu | 17 | 55 s | 123 s |
| Windows | 14 | 116 s | 163 s |

The required check ended after 181 s, and the SonarQube Cloud job after 194 s. The Windows core-2
shard, which failed in the first run, succeeded in 82 s. The longest job, the Windows browser-2
shard at 116 s, is 4 s under the two-minute limit of a job.

In the next run, [52187696998](https://github.com/ffroliva/musectl/actions/runs/52187696998), the
Windows browser-1 shard was cancelled at that limit after its 377 tests had passed in 61 s: the
step that installs Chromium took 47 s, against 28 s in the first run. The browser tests therefore
run in three slices instead of two.

## Consequences

- A push to `develop` and a pull request use no macOS runner. macOS is checked on a push to
  `main`, on the weekly schedule and by hand.
- The slices of a shard are balanced by measured test time (`scripts/ci/shard_times.py`), and a
  weekly workflow opens a pull request when new times narrow the gap between slices.
- The pull request run that succeeded ended in about three minutes with two browser slices. A push to `develop` with these
  changes is not measured yet.
