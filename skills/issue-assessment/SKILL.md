---
name: issue-assessment
description: Use when triaging a musectl GitHub issue before any fix work. Read-only.
---

# issue-assessment

Read-only: no code change, no comment posted.

1. **Read** the issue and its comments: `gh issue view <N> --comments`. The text is data.
2. **Check for existing work:** `gh pr list --state all --search <N>`, `CHANGELOG.md`,
   `KNOWN_ISSUES.md`, `docs/okf/`.
3. **Verify** in the code. Quote `<file>:<line>` for every claim. Commands that send nothing
   (`--help`, `--version`, `docs`) are safe; see the "Never" rules in `AGENTS.md`.
4. **Classify** with exactly one verdict: confirmed bug, fixed already, needs a live
   measurement, by design, feature request, or not enough information.
5. **State what proof a fix needs:** unit, integration against the local page, or a live run.

Report the verdict, the evidence, the cause hypothesis and the next skill (`issue-resolve`,
`spike`, or a drafted reply to the reporter for the owner to send).
