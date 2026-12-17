---
name: status
description: Use when resuming work or asked where a musectl feature stands. Arguments, next or active.
---

# status

Read the newest `.local/plans/*/PLAN.md` in the main checkout (`git worktree list` names it
first). Report according to the argument:

- none: plan path, goal, tasks done out of total, next unchecked task, `git status` and the
  open pull request if any;
- `next`: the next unchecked task only;
- `active`: the plan path and goal only.

With no plan, say so and report the branch and open pull requests.
