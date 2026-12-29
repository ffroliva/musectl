---
name: sonar
description: Use when the SonarQube Cloud analysis of a musectl branch or pull request reports issues.
---

# sonar

The analysis runs in the `SonarQube Cloud` job of `.github/workflows/ci.yml`, project
`ffroliva_musectl`. The job is a required check on `develop` and fails with the quality gate.

1. `gh pr checks <N>`, then open the analysis linked from the job or the pull request.
2. Read each issue and hotspot on new code, and new-code coverage and duplication.
3. Fix at the cause, test first when behaviour changes. A false positive is explained to the
   owner; a rule is never disabled and a file never excluded to pass the gate.
4. `check`, push, and read the new analysis. Repeat until the gate passes with no new issue.
