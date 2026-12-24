---
name: predict
description: Use before a high-stakes change such as a transport, sign-in, session storage, stored data or command surface change.
---

# predict

Judge the proposal from five positions, one at a time, before any code exists.

| Position | Asks |
|---|---|
| Architect | Do `domain`, `application`, `adapters`, `cli` and `mcp` keep their direction? |
| Security and privacy | Can a session, URL or prompt leak? Is a new host contacted? |
| Quota and reliability | Can a prompt be sent twice? Is bad input refused before sending? |
| User of the CLI and MCP | Do exit codes, JSON keys, flags or files change for scripts? |
| Devil's advocate | What if it is not built? What is the smaller change? |

Verdict: **GO**, **CAUTION** (list the conditions) or **STOP** (state what would change it),
with the risks ranked. Then `scenario`.
