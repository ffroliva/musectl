---
name: spike
description: Use when a claim about muse.ai is unproven, especially before saying that something is broken, missing or impossible.
---

# spike

A selector that finds nothing is evidence about the selector, not about muse.ai.

1. **Ask one question** and write down, before running, what each possible result means.
2. **Use the cheapest source that answers it:** the code, `docs/okf/`, the live verification
   records, `tests/spike/`, then a new probe.
3. **A live probe needs the owner's approval.** Scripts in `tests/spike/` contact muse.ai and
   are never run unasked. `--debug-wire` prints the shape of Noise requests and responses,
   without values.
4. **Never** send a prompt to find something out without approval, and never re-send one.
5. **Record** the finding, the date and how it was measured in `docs/okf/`. Raw captures,
   session files and HAR files are never committed.

A spike is the first step, not the deliverable. An inconclusive result is a result: the claim
stays unknown.
