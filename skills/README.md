# Project skills

The development workflow of `musectl`, for any coding agent. Routing is in
[AGENTS.md](../AGENTS.md#skill-routing). These skills are for contributors; the skill that
ships to users of the tool is in [plugins/musectl](../plugins/musectl/skills/musectl/SKILL.md).

| Skill | When |
|---|---|
| [workflow](workflow/SKILL.md) | Handed an issue, a pull request or a feature |
| [issue-assessment](issue-assessment/SKILL.md) | Triage an issue |
| [issue-resolve](issue-resolve/SKILL.md) | Fix a bug whose cause is not proven |
| [spike](spike/SKILL.md) | Claim that muse.ai does or cannot do something |
| [predict](predict/SKILL.md) | Change a transport, sign-in, stored data or a command |
| [scenario](scenario/SKILL.md) | Start a feature: edge cases |
| [plan](plan/SKILL.md) | Start a feature: tasks |
| [status](status/SKILL.md) | Resume work |
| [check](check/SKILL.md) | Commit |
| [branch-review](branch-review/SKILL.md) | Open a pull request |
| [pr-council-review](pr-council-review/SKILL.md) | Review a pull request |
| [sonar](sonar/SKILL.md) | Merge a pull request |
| [optimize](optimize/SKILL.md) | See the suite pass three minutes |
| [live-verify](live-verify/SKILL.md) | Claim a muse.ai behaviour works |
| [doc-review](doc-review/SKILL.md) | Ship documentation or a release |
| [changelog](changelog/SKILL.md) | Ask what is unreleased |
| [known-issues](known-issues/SKILL.md) | Explain a failure |
| [release](release/SKILL.md) | Cut a release |

After adding or renaming a skill, run `uv run python scripts/ci/generate_skill_wrappers.py`.
