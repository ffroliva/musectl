# Live verification summary

Every recorded run of `musectl` against the live muse.ai site, taken from the per-release
verification records. Failures from the first pass are kept beside the passing counts, and
untested environments are listed under **Not run**.

## Release runs

| Version | Date | Platform | Plan | Passed | Failed first | Not run |
|---|---|---|---|---|---|---|
| [0.5.1](LIVE_VERIFICATION_v0.5.1.md) | 2026-12-30 | Windows 11 | Free (1 account) | 46 of 49 in the live suite with a reused session (373 s); then 8 of 8 (55 s): the two failed cases and their neighbours again; then 2 of 3 with a sign-in by a person (23 s) | 2 of 49 (`voice tts --timings` lacked the optional extra, `library list --view images` ended once with exit 42); `auth login` saved the session but could not read the account | The three video generations (weekly video limit reached); macOS and Linux; paid plans |
| [0.5.0](LIVE_VERIFICATION_v0.5.0.md) | 2026-12-28 | Windows 11 | Free (1 account) | 48 of 52 in the live suite with a reused session (1,911 s); then 3 of 3 (381 s): the two unsent cases and `voice timings-model` again | 3 of 52 (`voice tts --timings` lacked the optional extra, `video t2v` got no file from Muse, `video i2v` was refused as busy) | `auth login` on the release source; macOS and Linux; paid plans |
| [0.4.0](LIVE_VERIFICATION_v0.4.0.md) | 2026-12-24 | Windows 11 | Free (1 account) | 50 of 52 in the live suite (654 s); then 2 of 2 (`image t2i`, `image i2i`, 39 s) after fixing the image reader | 2 of 52 (`image t2i`, `image i2i` exited 44 on the viewer preview; fixed and re-run); 2 earlier starts stopped at sign-in (`login-timeout`, unread account lookup) without sending a prompt | Two profiles on two accounts; end of a run on a used-up quota; a style in two-speaker `voice tts`; macOS and Linux; plans other than Free |
| [0.3.0](LIVE_VERIFICATION_v0.3.0.md) | 2026-12-15 | Windows 11 (Python 3.13) | Free (1 account) | 31 of 37 in the empty-home suite without `auth login` (10.1 s), plus all 6 generation commands on a saved session; 37 of 38 in the post-release full suite (643 s); 14 of 14 MCP read calls and 3 of 3 MCP generation calls | 6 of 37 in the empty-home suite (generation tests stop without a saved session); 1 of 38 in the post-release suite (`test_mcp_run_live_read_tools` did not expect the new `transport` key); pre-release `chat show main` (exit 43) and `chat media --since` plain date (both fixed and re-run live) | Two-speaker `voice tts`; rate-limit stop on `chat media` and `chat sync --all`; live (86) vs cached (92) `chat media` difference; macOS and Linux; plans other than Free |
| [0.2.0](LIVE_VERIFICATION_v0.2.0.md) | 2026-12-14 | Windows 11 | Free (1 account) | 15 of 19 in the live suite; 1 MCP picture and 11 recipe commands on the same wheel | 4 of 19 (`credits` test expected a `status` key though the command exited 0; `image i2i`, `video i2v`, `video r2v` timed out after 600 s or 1200 s with a 1x1 pixel 69-byte PNG; all three passed with real pictures in the recipes) | MCP tools other than status, credits and image; `mcp setup` outside a temporary Codex config; live origin check on captured media; macOS and Linux; plans other than Free; refusals and used-up quota; messages over 766 chars; markdown beyond emphasis and backticks; `--version` and typo suggestions |

Earlier pre-rename measurements taken on 2026-12-13 under the name `muse-media` (Windows 11,
Free plan, three live runs per command plus a wheel smoke run) are recorded under
[Earlier runs in v0.2.0](LIVE_VERIFICATION_v0.2.0.md#earlier-runs) and are excluded from the
release counts above.

## Platform and plan coverage

- **Platforms run against muse.ai:** Windows 11 only. On macOS and Linux, CI installs the wheel
  and runs the offline tests, with no live muse.ai run; see [First run](FIRST_RUN.md).
- **Plans run against muse.ai:** Free plan only, on one account per release session. Paid plans
  and multi-account profiles against two separate accounts remain unverified.
- **How results are collected:** each release record is generated from an opt-in run of
  `tests/e2e/test_live_commands.py` with `MUSECTL_LIVE=1`; see [Testing](TESTING.md#e2e-live).

The muse.ai site can change at any time; a past live pass does not guarantee that the site
behaves the same way today.
