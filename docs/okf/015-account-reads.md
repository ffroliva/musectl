---
type: Observation
title: "OKF-015: Goals, scheduled tasks and connectors"
description: "Observed key names and types of the muse.ai replies for goals, scheduled tasks, task runs and connectors, read over the Noise transport."
tags: [account]
verified:
  - { by: "process:live-observation", at: 2026-12-29 }
---

# OKF-015: Goals, scheduled tasks and connectors

**Status:** Verified for the key names and value types below; see [Unknown](#unknown) for the rest
**Date:** 2026-12-29
**Method:** reads of each route over the Noise transport. Only key names, value types and the words
of `status`, `mode`, `state` and similar fields were kept.

## Finding

Every reply is an object `{"ok": true, "result": {...}}`.

| Route | `result` holds | Keys that musectl reads |
|---|---|---|
| `GET /goals` | `goals`, `warnings`, `pagination` | `goal_id`, `title`, `status`, `summary`, `description`, `last_activity_at` |
| `GET /goals/<id>` | `goal`, `updates`, `associations` | the same keys, inside `goal` |
| `GET /tasks` | `schedules`, `invalid` | `id`, `title`, `mode`, `enabled`, `pausable`, `schedule_key`, `cadence`, `timezone`, `next_run_at_utc` |
| `GET /tasks/runs` | `runs` | `run_id`, `job_id`, `status`, `trigger_reason`, `scheduled_for_utc`, `result_summary`, `error_text` |
| `GET /connectors` | `connectors` | `id`, `name`, `description`, `state`, `needs_reauth`, `supports_multiple_accounts`, `is_custom`, `management_kind` |
| `GET /connectors/<id>` | the connector itself | the same keys |
| `GET /connectors/<id>/accounts` | `accounts` | `account_id`, `display_name`, `connected`, `needs_reauth` |

- The id of a goal is `goal_id`. Its times are ISO 8601 text.
- `pagination` holds `has_next_page`, true or false.
- `GET /goals/<id>` answers an id in the right form that does not exist with HTTP status 404, and an id
  in a wrong form, such as one character short, with 400. An unknown id gave 404 on
  `GET /connectors/<id>` and on its `accounts` route.
- A task's `title` can be `null`, and its `pausable` can be missing. `next_run_at_utc` and `scheduled_for_utc` are integers in seconds.
- `GET /tasks/runs` accepts `limit` and `job_id`. With `job_id` every returned run had that id, and an
  unknown id gave an empty list. A `limit` of 100 was accepted and gave 100 runs. The `job_id` of a run can name a task that `GET /tasks` no longer
  lists.
- A task's `cadence` is an object with a `kind`. Two kinds were seen: `interval` with an integer
  `interval_seconds`, and `daily` with a text `time`.
- The `state` of a connector was `connected` or `disconnected`.
- An entry of `accounts` has `account_id` and `display_name` (text), `is_default`, `connected` and
  `needs_reauth` (true or false) and `avatar_url`. The list can be empty.
- For a connector that supports a single account, one read of the accounts route was answered with
  HTTP status 404.

## Consequences

- `goals list` prints a note when `has_next_page` is `true`, and `truncated` holds its value with
  `--json`. musectl reads the first page only.
- `tasks list` prints the kind alone for a cadence of another kind.
- `goals show` and `connectors show` end as `not-found` when Muse answers the id with status 400 or
  404. Status 400 to any other read ends as `protocol-changed`.
- `connectors show` reads the accounts unless `supports_multiple_accounts` is `false`, and reports
  status 404 there as accounts that could not be read.

- `tasks pause` and `tasks resume` send `POST /api/tasks/<id>/pause` or `/resume` without a body, and
  accept only the state that `GET /tasks` shows afterwards.
- A task without `pausable` can be paused; only the value `false` refuses `tasks pause`.

## Changes

One task was paused and resumed on 2026-12-29 with `POST /api/tasks/<id>/pause` and `/resume`, where `<id>`
is the `id` of `GET /tasks`. Each request was sent once. The next read of `GET /tasks` showed `enabled` as
`false` after the pause and `true` after the resume. Afterwards every field that musectl prints for the task
was as before.

## Unknown

- What `POST /api/tasks/<id>/pause` and `/resume` answer: the reply is not read.
- Whether `GET /tasks` can lag behind a change of `enabled`, and the `pausable` of a paused task.
- How the next page of goals is requested, and whether the other lists have pages.
- Whether every connector with a single account answers the accounts route with status 404.
- Other kinds of cadence, and the entries of `invalid` and `warnings`.
- The largest `limit` that `GET /tasks/runs` accepts; 100 is the largest that was sent.
- How `GET /connectors/<id>` answers an id in a wrong form.
