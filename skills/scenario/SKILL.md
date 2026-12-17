---
name: scenario
description: Use after predict and before plan, to list the edge cases a musectl feature must handle.
---

# scenario

Go through each dimension and write the cases that apply:

sign-in and session expiry; profiles and locks; muse.ai page or wire change; timeouts and
dropped connections; a prompt that may have been sent; input validation before sending;
exit codes and problem types; Windows, macOS and Linux paths and encodings; stored data and
migration; `--json` output; MCP parity; non-interactive use.

Output a table ranked by severity (case, expected behaviour, test tier), then `Given / When /
Then` text for every Critical and High row. Those rows are the tests of the plan. Save it to
`.local/plans/<date>-<slug>/SCENARIO.md` in the main checkout.
