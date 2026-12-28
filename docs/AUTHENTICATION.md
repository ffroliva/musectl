# Authentication

musectl reuses a muse.ai session after a person signs in once in a browser window.
Later commands use the saved session through the Noise transport or a headless browser.
The person enters the password on muse.ai. musectl does not request or read it.

!!! warning "Treat the home folder like a password"
    It holds live cookies. On Windows, `session.json` is protected with the Windows Data Protection API for the current user, so a copied file cannot be read by another user or computer, though other programs running as the same Windows user can still read it. On macOS and Linux, `session.json` is stored as plain text with mode `0600`, and anyone who can copy it can use the account until the session ends.

!!! note "Verification status"
    `auth login` is tested in a headless browser against a local copy of the page. A person signed in with it on Windows for the [0.2.0 live verification](LIVE_VERIFICATION_v0.2.0.md); macOS and Linux are not measured.

## Session storage

The home folder is `~/.musectl`, or the folder named by `MUSECTL_HOME`.

| Path | Content |
|---|---|
| `session.json` | The saved browser storage state: the cookies and origin storage of muse.ai only |
| `musectl-profile-*/` | A temporary browser profile, present only while `auth login` runs |
| `account` | A short hash that identifies the Muse account signed in |
| `generate.lock` | Lock that allows one generation at a time |
| `login.lock` | Lock that allows one `auth login` at a time |

The files above are in the profile folder, `profile_<name>/`. Once `account` is known, a
generation also takes `locks/<account>.lock` in the home folder, so profiles of one account share
it. Restart a running `musectl mcp run` after `auth logout` of its profile.

`session.json` is replaced atomically. On macOS and Linux every save writes plain text and sets
the home folder to mode `0700` and `session.json` to `0600`, which also tightens a home folder
created with looser modes. On Windows these permission bits do not apply; `session.json` is
protected for the current user with the Windows Data Protection API (other programs running as
that user can still read it), and a plain-text file from an earlier release is replaced with a
protected one the next time a command reads it. A protected file copied from another user or
computer, or a damaged file, is refused with [`not-logged-in`](problems.md#not-logged-in) before
anything is sent; run `musectl auth login` again. See
[Security](SECURITY.md#windows-folder-permissions) for the access a new home folder receives.

Earlier releases kept a persistent `profile/` folder; `auth login` and `auth logout` remove
it when they find it. They also remove any `musectl-profile-*` folder left by a login that was
killed, and the profiles of the 0.2.0 release candidate: folders named `profile-` followed by eight characters from
`a`-`z`, `0`-`9` and `_` that hold Chromium's `Default/` folder. Other files and folders whose
name starts with `profile-` are left in place.

If the home folder cannot be created or made private to the current user, for example because
it belongs to another user, the command fails with
[`invalid-input`](problems.md#invalid-input) before anything is written.

## Commands

### `musectl auth login`

The command opens a visible browser at muse.ai with a new, empty profile and waits up to
300 seconds for sign-in. It requires a display.

The browser handles the interactive sign-in. When the cookies for the Muse authentication
endpoint change, the command checks them directly with `POST /api/auth/check`. Only an HTTP
200 response with a JSON boolean `"ok": true` confirms sign-in. The command waits for new
cookies after a rejection. A visible chat alone cannot replace the saved session.
The check works independently of the browser's display language.

Only cookies whose domain is `muse.ai` or a subdomain of it are saved, together with the origin
storage of origins on those hosts. Cookies and origin storage of every other site used during
sign-in are dropped. The output names the cookie domains kept and dropped, never their values;
with `--json` they are the `cookie_domains_kept` and `cookie_domains_dropped` lists. The
temporary profile is deleted when the browser closes, whether sign-in succeeded or not. If
sign-in fails and the profile cannot be deleted at that moment, the command reports the
sign-in failure, and the next `auth login` or `auth logout` deletes the profile.

If no cookie and no origin storage of muse.ai remains after this filter, nothing is saved, an
earlier saved session stays as it was, and the command fails with
[`not-logged-in`](problems.md#not-logged-in). Origin storage of muse.ai alone counts as a
session.

Only one `auth login` runs at a time: a second one fails with [`busy`](problems.md#busy) and
leaves the running sign-in and its profile untouched. `auth logout` also fails with `busy` while
a sign-in runs, and removes nothing.

```sh
musectl auth login
```

Failures include [`login-timeout`](problems.md#login-timeout),
[`protocol-changed`](problems.md#protocol-changed), [`rate-limited`](problems.md#rate-limited),
[`network`](problems.md#network), [`browser-unavailable`](problems.md#browser-unavailable),
[`busy`](problems.md#busy) when a browser profile cannot be deleted. The temporary profile is
retried for about two seconds after the browser closes; if it still cannot be deleted, the
command reports `busy` even though `session.json` is already saved, and `auth logout` removes
the leftover folder.

### `musectl auth status`

By default the command checks the saved session over the Noise transport, with a headless
browser as a fallback. Exit code 0 means the session check succeeded. Exit code 3 means
there is no saved session or Muse did not recognize it (see
[`not-logged-in`](problems.md#not-logged-in)).

```sh
musectl auth status
musectl auth status --json
```

### `musectl auth logout`

Deletes the profile's folder, after a confirmation that `--yes` (`-y`) skips: first any browser
profile of musectl (`profile/`, a `musectl-profile-*` folder left by a login that was killed, and
the profiles of the 0.2.0 release candidate), leftover temporary session files and `session.json`,
then everything else in the folder, run history and conversation cache included.

```sh
musectl auth logout
musectl auth logout --profile work --yes
```

It removes the local copy only. **It does not revoke the session at Muse**: on macOS and Linux,
or under the same Windows user account, a copy of
`session.json` made earlier may keep working until Muse ends the session. If a file cannot be
removed, for example because the sign-in browser is still open, or a sign-in or generation is
running, the command reports [`busy`](problems.md#busy); run it again afterwards. There is no
rename command: sign in under the new name, then log out of the old one. See
[What `auth logout` removes](PRIVACY.md#what-auth-logout-removes).

## Session expiry

How long a Muse session lasts is unknown. When it has expired, commands exit 3 with
[`not-logged-in`](problems.md#not-logged-in); run `musectl auth login` again. The same
problem is reported when the page loads too slowly or muse.ai changes its page and the
chat box is not found.

## Several accounts

### One Muse account per Meta account

muse.ai signs in through Meta. The Muse account belongs to the **Meta account**, not to the
email address typed at sign-in. A Meta account can hold several email addresses and phone
numbers (Meta's Accounts Centre lists them under *Contact info*), and Meta states that any of
them gives access to every profile in that Accounts Centre. Each of them therefore opens the
same Muse account, with the same weekly usage, top-up balance and chats
([OKF-010](okf/010-accounts.md)).

| Goal | What it needs |
|---|---|
| Two Muse accounts, each with its own usage and top-up | two Meta accounts that share no email address or phone number |
| One Muse account reached from two addresses | nothing: both addresses already sign in to it |

Before signing in a second account, check that its address is not listed under *Contact info*
of the first account's Accounts Centre. If it is, `auth login` with that address saves a second
copy of the first account.

### Profiles

Each profile in the same home folder has its own session, history and cache. Two profiles may
hold one account; `auth login` warns, and `auth list` shows it:

```sh
musectl auth login --profile work
musectl auth list
musectl auth use work
```

`--profile NAME` chooses a profile for one command. See [Profiles](USAGE.md#profiles) for how
a profile is chosen and what it holds.

### Separate home folders

A separate home folder (`MUSECTL_HOME`) also holds a separate set of profiles, settings and
telemetry:

```sh
export MUSECTL_HOME="$HOME/.musectl-second"
musectl auth login
```

In PowerShell:

```powershell
$env:MUSECTL_HOME = "$HOME\.musectl-second"
musectl auth login
```
