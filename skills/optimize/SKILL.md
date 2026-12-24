---
name: optimize
description: Use when the musectl test run passes three minutes, CI is slow or the suite prints the time-budget warning.
---

# optimize

The budget is three minutes for `uv run pytest --cov -n 4` (`docs/TESTING.md#time-budget`).

**Never weaken:** no skip, `xfail` or deselection, no looser assertion, no smaller test data,
no longer timeout.

1. **Measure** the same command twice: `--durations=25`, and the gap between the first and the
   last worker to finish. For CI, read the job and step times with `gh run view <id>`.
2. **Name the cause** before changing anything: real waits, repeated setup, one worker left
   behind, install time, or a slow step on the required path.
3. **Pin it** with a test where the cost can be counted (calls, launches), never with a time
   threshold.
4. **Fix the cost.** Adding workers or shards is not a fix.
5. **Compare** base and change in alternating runs, at least two each. A gain smaller than the
   difference between two runs of the same code is not a gain.

Report before and after times, and what was not measured.
