---
type: Observation
title: "OKF-010: Accounts"
description: "Observed muse.ai accounts: one Muse account per Meta account, so every email address of that Meta account signs in to the same usage and chats."
tags: [account]
verified:
  - { by: "process:live-observation", at: 2026-12-17 }
---

# OKF-010: Accounts

**Status:** Verified
**Date:** 2026-12-17
**Method:** two musectl profiles signed in with `musectl auth login`, each with a different email
address of the same Meta account; `musectl credits --json` and `musectl chat list --json` read
for each profile; Meta's Accounts Centre read in a signed-in browser.

## Finding

muse.ai has no accounts of its own: sign-in goes through Meta, and the Muse account belongs to
the Meta account. Meta's Accounts Centre lists the Muse profile beside the other profiles of
the Meta account (Facebook, Instagram, Threads, Meta AI) and says that the email addresses and
phone numbers under *Contact info* can be used to access any profile in that Accounts Centre.

Two profiles signed in with two different email addresses of one Meta account returned the same
account:

| Read | First profile | Second profile |
|---|---|---|
| `resets_at` (weekly usage) | identical, to the second | identical, to the second |
| `topup_balance` | identical | identical |
| `chat list`, newest three conversations | the same ids | the same ids |
| main chat history | the same messages | the same messages |

Each `auth login` runs in a new, empty browser profile, so no cookie from the first sign-in
reached the second; Meta resolved both addresses to one account.

## Consequences

- Signing in with another email address of the same Meta account does not give another Muse
  account, another weekly allowance or another top-up balance.
- A second Muse account needs a second Meta account that shares no email address or phone
  number with the first.
- An email address can join a Meta account without a separate sign-up, for example when an
  account that used it is added to the same Accounts Centre. Where an address belongs is shown
  under *Contact info* in that Accounts Centre.
- `auth login` stores a short hash of the id of the account's main chat, and reports profiles
  whose hashes match. Both addresses above showed the same main chat id.

## Unknown

- Whether two different accounts can show the same main chat id. Not measured.
