# Security

## Is musectl safe to use?

musectl is open source under the MIT License and runs on the user's own computer. It does not ask
for or store a password. On Windows, it protects the saved muse.ai session with the Windows Data
Protection API for the current user, though other programs running as that user can still read it;
on macOS and Linux, the session is stored as plain text with owner-only file permissions, so that
folder needs the same protection as a password. Whoever holds a readable copy of the session can act
as the whole Muse account (read chats, Feed, library and workspace files, send messages, change
account settings and spend quota and tokens), not only spend media quota. `musectl auth logout`
deletes the local copy only and does not revoke the session at Muse, so an earlier copy may keep
working until Muse ends the session. It automates the muse.ai website instead of using an official
API, so Meta's terms apply to the account. Generation uses the account's own quota, and the MCP
generation tools are off until they are turned on.

## Threat model

musectl runs on one user's machine and acts with that user's muse.ai session.

| Asset | Risk | What limits it |
|---|---|---|
| Saved session (`profile_<name>/session.json`, temporary `profile_<name>/musectl-profile-*/` during sign-in) | Whoever copies it can use the account (or another program running as the same Windows user) | Only muse.ai cookies and origin storage are saved; the sign-in profile is deleted after each login, or by the next login or logout if it could not be; a login that keeps no muse.ai data saves nothing; owner-only modes on macOS and Linux; folder permissions and current-user Windows Data Protection API on Windows |
| Quota and tokens | Spent by an unintended or repeated prompt | Checks before sending; one generation at a time; no automatic resend |
| MCP account quota and local files | An agent spends quota or reaches files outside its output area | Generation off until `MUSECTL_MCP_SPEND` is set; `--no-spend`; per-process generation limit; duplicate-prompt window; resolved paths stay under `--root` and outside the musectl home |
| Local files | Overwritten by a result | Existing files are never overwritten |
| Settings in the working folder | A `./.env` that came with a folder redirects the session or lifts a limit | It cannot set the home, replace the stored profile or loosen the stored spending and history settings; it can choose a profile while none is stored, and the transport, and turn the history off, which removes the command line's duplicate guard (a generation limit then refuses to generate) |
| Browser | A web page breaks out of its process | The Chromium sandbox, requested on Windows and macOS and measured on Windows; on Linux the browser runs without it |
| Error messages | A session URL or link leaks into logs | Unexpected errors name the error class only; links in Muse's replies are replaced with `[link]` |
| Speech prompt | A crafted speaker or voice value adds a parameter to the message | Restricted characters; values starting with `-` or containing ` --` are refused |

Out of scope: another program or person with access to the same user account or the home
folder, and the security of muse.ai itself.

## What the tool does not do

- It does not ask for, read or store a password.
- It sends no telemetry other than the weekly report of usage counters described in
  [Privacy](PRIVACY.md#weekly-upload), and sends that only after `musectl telemetry on`. An installation whose earlier notice announced an upload without consent sends nothing until then. The browser transport's traffic is that of the browser it drives.
  The Noise transport is a network client of its own: it sends the saved session cookies to
  `muse.ai` over HTTPS, then opens a TLS WebSocket to the Hatch endpoint (`hatch.metaaivm.com`)
  secured with `Noise_XX_25519_AESGCM_SHA256`. Its HTTPS requests to `muse.ai` (the Noise
  bootstrap and the sign-in cookie check) send a fixed Chrome 134 `User-Agent` header
  (`Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36`),
  not a `musectl` `User-Agent`: a plain HTTPS request to `muse.ai` carrying `musectl`'s own
  `User-Agent` was answered with HTTP status 403
  ([OKF-006](okf/006-usage-and-token-balance.md)). See [Privacy](PRIVACY.md#noise-transport).
- It does not revoke a session: `auth logout` deletes the local copy only.
- On macOS and Linux, it does not encrypt the saved session. On Windows, `session.json` is
  protected with the Windows Data Protection API for the current user, which does not stop other
  programs running as the same user from reading it.
- Local generation history is stored in `history.db`; prompt retention follows
  `MUSECTL_HISTORY` (`store`, `redacted` or `off`). Prompts, attachments and results also remain
  in the muse.ai chat of the account.

## Where secrets live

| Secret | Location |
|---|---|
| Session cookies and storage of muse.ai | `~/.musectl/profile_<name>/session.json` (or `$MUSECTL_HOME`) |
| Sign-in browser profile, while `auth login` runs or until the next login or logout after a killed or failed sign-in | `~/.musectl/profile_<name>/musectl-profile-*/` |
| Generation history | `~/.musectl/profile_<name>/history.db` (or `$MUSECTL_HOME`) |

Keep the home folder out of repositories, shared drives, backups that others can read and bug
reports.

`auth login` saves only cookies whose domain is `muse.ai` or one of its subdomains, and only
the origin storage of origins on those hosts. Data that other sites used during sign-in set in
the browser is dropped before the session is written. The sign-in browser profile, which holds
that data while the window is open, is deleted when the browser closes. A profile left by a
killed sign-in, or one the browser still held when sign-in failed, is deleted by the next
`auth login` or `auth logout`. Only one `auth login` runs at a time, so a second one never
deletes the profile of a sign-in in progress; `auth logout` fails with `busy` until it ends. If no cookie and no origin storage of muse.ai
remains, nothing is written and an earlier `session.json` is kept as it was.

On macOS and Linux, `session.json` is set to mode `0600` before it is moved into place, whatever
the umask. A home folder that cannot be created or set to mode `0700`, for example one owned by
another user, stops the command with `invalid-input` before anything is written; the message
does not include the path.

On Windows, `session.json` is protected with the Windows Data Protection API for the current user
so a file copied to another user or computer cannot be read; other programs running as the same
user can still read it. A plain-text file from an earlier release is still read and replaced with
a protected one.

## Windows folder permissions

The POSIX modes `0700` and `0600` do not apply on Windows. musectl creates the home folder and
the temporary sign-in profile with `os.mkdir(path, 0o700)` (`tempfile.mkdtemp` for the
profile). The effect of that call was measured with `icacls` by creating one folder with
`os.mkdir(path, 0o700)` and a control folder with plain `os.mkdir(path)` in the same parent:

| CPython | Folder created with mode `0o700` | Control folder |
|---|---|---|
| 3.12.11 | Inheritance disabled; full control for SYSTEM, Administrators and OWNER RIGHTS only | Inherits every entry of its parent folder |
| 3.13.7 | Inheritance disabled; full control for SYSTEM, Administrators and OWNER RIGHTS only | Not measured |

On 3.12.11, a file created inside such a folder with `tempfile.mkstemp` (as `session.json` is)
inherits exactly these three entries, and a folder created there with `tempfile.mkdtemp` (as
the sign-in profile is) receives the same protected entries. Other CPython patch releases are
not measured. On Windows, a home folder that already exists keeps
its own access control list: musectl does not change it.

## If a session is exposed

1. Run `musectl auth logout --profile NAME` for each exposed profile to delete its local copy.
2. musectl cannot revoke the session at Muse: deleting the local copy does not invalidate
   a copy taken elsewhere.

## Account and terms

musectl automates a web page with the user's account. It is not affiliated with or
endorsed by Meta. Whether a given use is allowed is governed by Meta's terms, which the user
is responsible for.

## Dependencies

The four runtime dependencies are `cryptography` (`>=51,<52`), `mcp` (`>=2.4,<2.5`), Playwright
(pinned to `1.65.3`) and `websockets` (`>=17,<18`). The documentation
build pins its packages by hash in `website/requirements.txt`.

## Automated checks

| Check | What it looks for | When it runs |
|---|---|---|
| ruff, `S` rules (bandit) and `BLE` | Insecure code patterns, and handlers that catch every error | Every pull request and `main` |
| pip-audit | Known vulnerabilities in the locked dependencies | Every pull request, `main` and weekly |
| gitleaks | Secrets in the history, merge resolutions included | Before a commit when it is installed, every pull request, `main` and weekly |
| zizmor | Weaknesses in the workflows and the Dependabot file | Every pull request, `main` and weekly |
| Dependabot | New versions of dependencies and actions, seven days after release | Weekly |
| Dependency review | A pull request that adds a vulnerable dependency | Pull requests, public repository only |
| sharpit | Errors that the code swallows in silence | Every pull request and `main` |
| Trivy | Known vulnerabilities with a fix in the container image | A pull request that changes the image, and weekly |
| CodeQL | Data-flow defects (OWASP Top 10, CWE) | `main`, pull requests and weekly, public repository only |
| OpenSSF Scorecard | Supply-chain practices | `main` and weekly, public repository only |

A pull request cannot be merged while ruff, pip-audit, gitleaks, zizmor, the dependency review or sharpit fails.
The Trivy scan is not a required check: its failure shows on the pull request and does not block the merge.

Every action is pinned to a commit. The release workflow builds and tests in a job without
publishing rights; the job that publishes runs no code from the repository.

## Verify a release

Releases are published to PyPI from GitHub Actions through Trusted Publishing with PEP 740
attestations (`attestations: true` in `.github/workflows/release.yml`), and release tags are
signed annotated Git tags.

To verify that a published wheel was built and published from `ffroliva/musectl`, run
`pypi-attestations` with `uvx`:

```sh
uvx pypi-attestations verify pypi --repository https://github.com/ffroliva/musectl pypi:musectl-0.5.1-py3-none-any.whl
```

A matching attestation exits 0 and prints `OK: musectl-0.5.1-py3-none-any.whl`. Replace `0.5.1`
with the published version being checked.

The one-line installers, `install.sh` and `install.ps1`, are not covered by an attestation. The
documentation site serves them from `develop`, not from a signed tag, and they run the current `uv`
installer from astral.sh when `uv` is missing. Read the script first, or install by hand with
`uv tool install musectl`, when that matters.

## Reporting

Report a security defect privately through
[GitHub's advisory form](https://github.com/ffroliva/musectl/security/advisories/new), not in a
public issue. Report other problems at
[github.com/ffroliva/musectl/issues](https://github.com/ffroliva/musectl/issues).

Never attach `session.json`, cookies, HAR captures, screenshots of a signed-in page or anything
from the musectl home (`~/.musectl` or `MUSECTL_HOME`).
Before posting a command or its output, remove conversation and media links, account
emails and balances, private prompt text, local paths (they carry the OS user name), Muse's
reply text, and conversation titles and IDs.
