---
type: Observation
title: "OKF-016: Approvals"
description: "Observed key names and types of the muse.ai reply that lists requests for the user's approval, used by approvals list."
tags: [account]
verified:
  - { by: "process:live-observation", at: 2026-12-29 }
---

# OKF-016: Approvals

**Status:** Verified for the key names and value types below; see [Unknown](#unknown) for the rest
**Date:** 2026-12-29
**Method:** two reads over the Noise transport on one account. Only key names, value types and the words of
`status` were kept.

## Finding

`GET /approvals` is not answered by the service that answers every other musectl request (0, the daemon). It goes
to service 1, the sentinel. The reply is `{"ok": true, "result": {...}}`, 177 KB for ten requests. `result` holds:

| Key | Holds |
|---|---|
| `pending_approvals`, `pending` | the waiting requests; both were empty |
| `recent_approvals`, `recent` | the last ten requests; every `status` was `approved` |
| `emitted_at_ms`, `schema_version` | whole numbers |

An entry of `recent_approvals` has `approval_id`, `status`, `requested_at_ms` (milliseconds), `display` and
`payload`. `display` has `summary_title`, `display_name`, `permission_question.text` and `short_explanation`. The
entries of `recent` hold similar keys without `display` around them. `payload` and the request context beside it
hold private data.

## Consequences

- musectl sends service 1 only for exactly `GET /approvals`. No other request can reach it.
- `approvals list` reads only `pending_approvals`, and never `payload`.
- `--debug-wire` prints only the size of this reply.

## Unknown

- The fields of a request that still waits, and whether it carries an expiry. musectl reads
  `request_expires_at_ms` when it is there; the name comes from
  [nikships/muse-cli](https://github.com/nikships/muse-cli) (MIT).
- The status words other than `approved`. musectl assumes `pending` for a request that waits.
- What an account without approvals answers. The same source names HTTP status 501.
- How a request is answered.
