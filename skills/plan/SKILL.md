---
name: plan
description: Use when a feature needs a task-by-task implementation plan before code.
---

# plan

1. Read the `predict` verdict and `scenario` table if present, and the code the change touches.
2. Ask only what neither answers, at most three questions.
3. Write `.local/plans/<date>-<slug>/PLAN.md` in the main checkout: goal, files touched, then
   small ordered tasks. Each task is one commit: `- [ ]` steps, the failing test first, the
   command that proves it.
4. End with the definition of done: the gates in `skills/workflow/SKILL.md`.
5. Have the plan reviewed by reviewers who did not write it, from at least two angles. Repeat
   until each approves the same revision. Record the gates as `skills/workflow/SKILL.md` says.

Plans are untracked working material. Nothing committed links into `.local/`. Show the plan
and wait for approval before executing it.
