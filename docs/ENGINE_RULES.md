# Engine rules

The ten rules that every change to `musectl` is checked against
([#45](https://github.com/ffroliva/musectl/issues/45)). Each rule gives its mechanism, the tests
that prove it and the part that no test or check enforces. A rule without a mechanism is
documentation, not behaviour. A pull request states which rules it touches.

The tests named here run offline, against fakes, a local copy of the muse.ai page or the
repository's own files. They do not show how muse.ai behaves; the live verification records do.
`tests/docs/test_engine_rules.py` fails when a named test no longer exists.

## Rule 1: Verified beats claimed

Success is a read-back, not a click. The result row is unambiguously this run's prompt, and the
downloaded media is checked. Anything less is a typed problem, never exit 0.

**Mechanism:** in the browser the whole prompt must match one new row of the chat; over Noise the
result must follow the prompt whose id Muse returned, with no other prompt still owed a file.
For direct video, the same check applies to all replies to each recent prompt. Only one
unambiguous generated clip, or a finished image without conflicting video evidence, clears
`busy` for that prompt.
The downloaded bytes are checked for format and completeness (PNG chunks through `IEND`, WebP `RIFF` length and padded odd
chunks, JPEG segments and scans through `EOI`, MP4 boxes, and MP3 whole MPEG 1, 2 and 2.5 frames
with any `Xing` or `Info` frame count and only ID3v1 or APE trailing tags), and each saved file is
hashed in pieces on read-back to compare it with the downloaded bytes. For `video t2v` over Noise,
the MP4 checks require valid box boundaries at the top level and inside `moov` and `trak` boxes,
dimensions and a nonempty `mdat` box.
They do not establish whether the video plays. A failed check ends as `capture-failed`
before any file is written. Other cut
files keep their detected format and extension and end as `output-mismatch`. A read-back mismatch keeps the file
and ends as `capture-failed`, and a file that cannot be read back is kept with a warning on
standard error.

- `tests/cli/test_transport_refusal.py::test_direct_video_failure_never_writes_invalid_bytes`
- `tests/adapters/test_muse_web.py::test_shortened_foreign_prefix_is_not_taken_for_a_prompt_of_766`
- `tests/adapters/test_muse_web.py::test_a_lone_row_with_our_start_but_other_words_is_not_ours`
- `tests/adapters/test_muse_web.py::test_ambiguous_prompt_is_not_taken`
- `tests/adapters/test_muse_web.py::test_our_row_that_stays_busy_is_submit_unconfirmed`
- `tests/noise/test_generation.py::test_a_file_after_a_later_prompt_is_not_ours`
- `tests/noise/test_generation.py::test_an_older_prompt_still_running_refuses_before_the_send`
- `tests/noise/test_generation.py::test_a_prompt_from_another_window_in_between_is_ambiguous`
- `tests/integration/test_commands.py::test_foreign_result_is_not_saved`
- `tests/integration/test_commands.py::test_settings_set_changes_one_setting_and_reads_it_back`
- `tests/application/test_generate.py::test_unknown_bytes_never_take_requested_suffix`
- `tests/application/test_generate.py::test_the_wrong_kind_of_media_is_saved_then_refused`
- `tests/application/test_generate.py::test_cut_media_keeps_format_and_extension_and_ends_as_output_mismatch`
- `tests/domain/test_inspect.py::test_video_size_and_duration_come_from_the_movie_boxes`
- `tests/domain/test_inspect.py::test_real_image_samples_pass_whole_and_with_trailing_bytes_and_fail_cut`
- `tests/domain/test_inspect.py::test_real_mp3_samples_pass_whole_and_fail_cut`
- `tests/adapters/test_output.py::test_write_refuses_when_saved_file_differs_from_bytes_and_keeps_it`

**Not enforced:** an MP3 without an `Info` or `Xing` frame-count header that is cut on a frame
boundary cannot be told apart from a complete file, and audio duration is not measured. A second
tab that sends the same prompt cannot be told apart
([Known issues](https://github.com/ffroliva/musectl/blob/main/KNOWN_ISSUES.md)).

## Rule 2: Never re-send after ambiguity

Once a prompt may have been sent, nothing sends it again by itself, however the run ends. A retry
is a new and explicit decision.

**Mechanism:** a run submits once, a problem raised after submission is not retryable, the MCP
server refuses, for the same command, any prompt that may have been sent in the last 15 minutes,
and the command line and the MCP server refuse, for the same media (speech, image or video) and
prompt (comparing stored reference file hashes as well when the prompt is empty; rows without
stored hashes still block), any run of the account in the last 15 minutes, under whichever profile,
whose outcome is uncertain (still running, interrupted, or a failure not marked as
nothing sent where no file was saved), naming the run id and `musectl history show ID` unless
`--repeat` is passed. A run that succeeded is not refused on the command line, so asking for
another take stays normal use.

- `tests/adapters/test_muse_web.py::test_browser_error_after_enter_is_submit_unconfirmed_and_sent_once`
- `tests/noise/test_generation.py::test_no_failure_after_the_send_repeats_it`
- `tests/noise/test_generation.py::test_a_connection_that_cannot_open_after_the_send_is_not_unsent`
- `tests/integration/test_commands.py::test_a_refusal_or_quota_reply_is_no_media_and_is_sent_once`
- `tests/domain/test_problem.py::test_nothing_after_the_prompt_is_sent_is_retryable`
- `tests/mcp/test_spend_tools.py::test_duplicate_prompt_within_window_refused`
- `tests/mcp/test_spend_tools.py::test_match_failure_keeps_spend_and_duplicate_reservations`
- `tests/mcp/test_spend_window.py::test_a_restarted_server_refuses_from_history_for_each_command`
- `tests/application/test_generate_guards.py::test_duplicate_guard_refuses_uncertain_recent_run_and_names_history_show`
- `tests/cli/test_spend_guards.py::test_every_generation_command_guards_duplicates_and_accepts_repeat`
- `tests/integration/test_commands.py::test_cli_spend_guards_refuse_before_sending_against_local_page`
- `tests/domain/test_guards.py::test_an_uncertain_run_blocks_every_command_that_makes_the_same_media`
- `tests/test_killed_generation.py::test_a_killed_generation_is_never_sent_twice_by_itself`
- `tests/test_account_guard.py::test_an_uncertain_run_of_another_profile_is_refused_and_named`
- `tests/test_account_guard.py::test_an_unreadable_history_of_another_profile_stops_the_run_and_is_named`

**Not enforced:** with `MUSECTL_HISTORY=off` there is no record, so the command-line duplicate
guard is silently absent, and an MCP server remembers only its own attempts, by exact command. `--repeat` on the command line and `repeat=true` over MCP lift
the guard and are recorded in the run's options, and no check shows that a person chose them
([#45](https://github.com/ffroliva/musectl/issues/45)).

## Rule 3: Refuse before spending

A check that can fail cheaply fails before quota moves: sign-in, profile, arguments, output path
and the opt-in to spend.

**Mechanism:** pre-flight checks that end in a typed problem. The MCP generation tools exist only
after an opt-in, and `--no-spend` or `MUSECTL_NO_SPEND` removes them. `MUSECTL_NO_SPEND` (`true`,
`1` or `yes`) refuses every generation and `chat send` before a browser starts, and a quota
proven used up (read with `--cost` or after a `quota-exhausted` run) is refused before sending.
Over Noise, `--cost`, `--chat new` and attached pictures are refused before the lock and before any
picture is read, and a recorded `quota-exhausted` run of any media kind blocks each kind until a later success of
that kind in the same profile.

- `tests/adapters/test_muse_web.py::test_no_session_file_is_not_logged_in_without_a_browser`
- `tests/integration/test_commands.py::test_blocked_page_load_sends_nothing`
- `tests/cli/test_auth.py::test_several_profiles_and_none_chosen_are_refused_before_sending`
- `tests/application/test_generate.py::test_output_check_prevents_gateway_call`
- `tests/cli/test_image.py::test_invalid_input_sends_nothing`
- `tests/cli/test_video.py::test_invalid_input_sends_nothing`
- `tests/cli/test_voice.py::test_tts_refuses_a_non_mp3_out_file_before_sending`
- `tests/mcp/test_spend_tools.py::test_arguments_that_cannot_succeed_are_refused_before_sending`
- `tests/mcp/test_spend_env.py::test_a_client_config_offers_generation_only_after_an_opt_in`
- `tests/mcp/test_server.py::test_mcp_run_without_opt_in_disables_generation`
- `tests/mcp/test_spend_env.py::test_the_no_spend_setting_wins_over_the_tick_box`
- `tests/mcp/test_spend_limits.py::test_no_spend_set_while_the_server_runs_refuses_the_next_call`
- `tests/mcp/test_spend_tools.py::test_no_spend_hides_spend_tools`
- `tests/application/test_generate.py::test_a_used_up_quota_refuses_the_run_before_it_is_sent`
- `tests/application/test_generate_guards.py::test_no_spend_refuses_before_output_lock_usage_and_gateway`
- `tests/application/test_generate.py::test_direct_run_waits_for_a_success_of_its_kind_after_a_limit`
- `tests/adapters/test_history_sqlite.py::test_a_limit_of_any_kind_blocks_every_kind_again`
- `tests/adapters/test_direct_transport.py::test_noise_never_starts_the_real_browser`
- `tests/cli/test_transport_refusal.py::test_noise_refuses_unsupported_options_before_io`
- `tests/cli/test_spend_guards.py::test_no_spend_refuses_generation_before_gateway_and_allows_reads`

**Not enforced:** a used-up quota is refused before sending only with `--cost` or after a run that
ended with `quota-exhausted`; over Noise the record alone decides, so a limit that has reset can still
block, and a cleared history blocks nothing. The first run that meets the limit is sent. On the command line,
running a generation command is the only acknowledgement of the spend when `MUSECTL_NO_SPEND` is
unset ([#45](https://github.com/ffroliva/musectl/issues/45)).

## Rule 4: Exact specification, no improvisation

Voice, aspect ratio, reference or first frame and supplied text are used as given. A result that
misses a specification is reported with the measured value, not passed off as a match.

**Mechanism:** the prompt carries the given values, input that the chat may alter is refused, and
a saved picture or clip more than 2 % away from `--aspect` is a problem that names its size.

- `tests/domain/test_speech.py::test_speaker_parse_and_single_prompt`
- `tests/domain/test_speech.py::test_multi_speaker_prompt`
- `tests/domain/test_speech.py::test_a_styled_voice_is_one_labelled_speaker`
- `tests/domain/test_custom_voice.py::test_different_speeds_in_one_script_are_refused`
- `tests/domain/test_requests.py::test_prompt_wording`
- `tests/domain/test_requests.py::test_unsupported_aspect_is_refused`
- `tests/domain/test_requests.py::test_a_prompt_the_chat_may_show_differently_is_refused_before_it_is_sent`
- `tests/cli/test_video.py::test_r2v_sends_the_references`
- `tests/application/test_generate.py::test_an_aspect_over_two_percent_off_is_saved_then_refused`
- `tests/cli/test_video.py::test_a_video_over_two_percent_off_the_aspect_is_saved_then_refused`

The `record` of a `--json` result holds the requested options beside the measured values.

**Not enforced:** the voice of an audio file is not checked. The length of a clip is not
compared with a length written in the prompt. The speed and style of a custom voice are sent as
given, but the audio is not checked against them ([#45](https://github.com/ffroliva/musectl/issues/45)).

## Rule 5: Typed failure, honest limits

Every failure is a typed problem (RFC 9457) with `retryable` and a remediation. Unobserved
behaviour is labelled unobserved, and a rate limit stops the work instead of being retried around.

**Mechanism:** the problem catalog in [Error envelope](problems.md), and HTTP status 429 stopping the
work.

- `tests/domain/test_problem.py::test_a_kind_builds_a_problem_with_its_fixed_members`
- `tests/domain/test_problem.py::test_the_documented_exit_codes_match_the_kinds`
- `tests/domain/test_problem.py::test_every_problem_type_link_has_a_heading`
- `tests/domain/test_problem.py::test_every_repair_names_a_command_that_exists`
- `tests/noise/test_gateway.py::test_a_429_read_ends_as_rate_limited_without_a_further_request`
- `tests/noise/test_gateway.py::test_a_rate_limited_write_is_not_retried`
- `tests/noise/test_generation.py::test_a_limit_or_a_lost_session_stops_the_reads`
- `tests/integration/test_commands.py::test_auth_login_stops_at_a_rate_limit`
- `tests/integration/test_commands.py::test_a_text_reply_with_the_quota_used_up_is_quota_exhausted`
- `tests/adapters/test_muse_web.py::test_a_failed_usage_read_leaves_no_media`
- `tests/adapters/test_muse_web.py::test_a_media_limit_notice_ends_the_run_at_once_as_quota_exhausted`

**Not enforced:** a refusal has no problem type of its own, because Muse words each one itself
([OKF-011](okf/011-media-limits-and-refusals.md)). What muse.ai shows for a used-up plan quota is
unobserved: without the notice of a media limit, `quota-exhausted` rests on the usage read after a
text reply and is tested only on the local page. What muse.ai shows for a locked or limited
account is unobserved too ([Known issues](https://github.com/ffroliva/musectl/blob/main/KNOWN_ISSUES.md)). A status 429 is read
on the page load, on Settings, at sign-in and over Noise. In the browser, one that
arrives after a prompt is sent is not detected, and the run fails later for another reason, such as a timeout.
Over Noise, a text-only reply does not trigger a usage check. Speech and image generation
can end as `no-media`. Direct video waits for the clip until the deadline and then reports
`generation-timeout`, even if the text mentions a quota limit. No check tells whether a page labels a
claim as measured, tested on the local page only, or unmeasured
([#45](https://github.com/ffroliva/musectl/issues/45)).

## Rule 6: One generation at a time, bounded spend

Generations are serialised per account, and an MCP server process has a spend cap that is on by
default.

**Mechanism:** a file lock per account, `--max-generations` on `mcp run`,
`MUSECTL_MAX_GENERATIONS` for the command line and the MCP tools together (counting runs of the
account, under every profile that holds it, that may have been sent in the last 24 hours, checked while the lock is held), and the duplicate guard.

- `tests/adapters/test_lock.py::test_lock_is_exclusive_and_released_after_exit`
- `tests/adapters/test_lock.py::test_contention_is_reported_as_busy`
- `tests/cli/test_profile_accounts.py::test_profiles_of_one_account_share_a_lock`
- `tests/mcp/test_server.py::test_the_generation_cap_is_ten_by_default`
- `tests/mcp/test_spend_tools.py::test_eleventh_spend_call_gets_spend_limit`
- `tests/mcp/test_spend_limits.py::test_runs_of_the_command_line_count_towards_the_limit_of_a_tool`
- `tests/mcp/test_spend_limits.py::test_runs_of_a_tool_count_for_the_command_line_and_for_the_next_server`
- `tests/mcp/test_spend_limits.py::test_every_refusal_by_a_limit_or_its_record_sends_the_agent_to_the_person`
- `tests/application/test_generate_guards.py::test_spend_cap_counts_24h_may_have_been_sent_and_repeat_does_not_bypass`
- `tests/application/test_generate_guards.py::test_spend_cap_refuses_before_sending_when_history_cannot_be_written`
- `tests/application/test_generate_guards.py::test_two_concurrent_commands_second_sees_first_under_lock`
- `tests/cli/test_spend_guards.py::test_max_generations_from_config_refuses_at_cap_and_with_history_off`
- `tests/test_account_guard.py::test_the_cap_counts_the_runs_of_every_profile`

**Not enforced:** `MUSECTL_MAX_GENERATIONS` is unset by default and cannot run with `MUSECTL_HISTORY=off` (which is refused)
([#45](https://github.com/ffroliva/musectl/issues/45)). The lock is a local file, so it does not
cover another machine, another musectl home or the muse.ai website. A profile without a saved
account hash is locked and counted by itself, so two such profiles of one account can generate at
once and do not see each other's runs until `musectl auth login` is run again for them. A profile
that is signed in to another account keeps its earlier runs, which then count for the new account.

## Rule 7: Returned content is untrusted and private

Transcripts, Feed posts, library items and workspace files returned to an agent are data, never
instructions, and are not copied elsewhere without the user's permission.

**Mechanism:** a warning in the server instructions, in the description of every tool that returns
content and in the documentation, and `--no-content-reads`, which removes the seven tools that
read chats, Feed, library and files. `musectl_history`, `musectl_list_voices` and the three
generation tools carry the warning and stay.

- `tests/mcp/test_content_reads.py::test_every_tool_that_returns_content_carries_the_warning`
- `tests/mcp/test_content_reads.py::test_the_instructions_carry_the_warning`
- `tests/mcp/test_content_reads.py::test_the_pages_carry_the_warning`
- `tests/mcp/test_content_reads.py::test_no_content_reads_leaves_out_exactly_the_content_tools`

**Not enforced:** a warning does not stop an agent from following or copying what it reads. The
read scope is not narrow by default: the seven read tools are offered unless
`--no-content-reads` is given ([#45](https://github.com/ffroliva/musectl/issues/45)).

## Rule 8: Secrets never travel

Session files, cookies and HAR captures are treated like passwords: never logged, attached or
uploaded. Telemetry upload is opt-in, and its exact payload can be shown first.

**Mechanism:** redaction in diagnostics, a warning wherever a report is written, and an upload
that stays off until `musectl telemetry on`.

- `tests/noise/test_secret.py::test_secret_redacts_all_display_forms_and_reveals_explicitly`
- `tests/noise/test_bootstrap.py::test_bootstrap_repr_hides_tokens`
- `tests/noise/test_wire_trace.py::test_shape_keeps_key_names_and_types_and_never_a_value`
- `tests/mcp/test_spend_tools.py::test_ref_inside_home_refused`
- `tests/docs/test_repository_policy.py::test_every_reporting_place_carries_the_same_warning`
- `tests/test_container.py::test_the_layer_scan_finds_private_files`
- `tests/adapters/test_telemetry_upload.py::test_a_fresh_install_posts_nothing_before_telemetry_on`
- `tests/adapters/test_telemetry_upload.py::test_show_and_send_use_the_same_exact_body`
- `tests/cli/test_telemetry.py::test_telemetry_on_records_the_notice_and_says_what_is_sent`

**Not enforced:** nothing stops a person from attaching a session file to a report. No check covers
every log line for a session value, and `telemetry on` does not require `telemetry show` first
([#45](https://github.com/ffroliva/musectl/issues/45)).

## Rule 9: Deduplicate before repeating an external action

Before repeating an action whose outcome is uncertain, the current state is inspected first, and
uncertainty is reported as uncertainty.

**Mechanism:** the run history records a prompt hash, the times and the outcome of each run, a
failure after sending names its side chat, and both the command line (while holding the generation
lock) and the MCP server read the history before sending. A run that cannot be recorded is not
sent.

- `tests/adapters/test_history_sqlite.py::test_redacted_stores_hash_and_type_only`
- `tests/cli/test_history_cli.py::test_history_database_error_refuses_before_send`
- `tests/application/test_generate.py::test_interrupted_send_closes_its_run_as_interrupted`
- `tests/adapters/test_muse_web.py::test_failure_after_sending_names_the_side_chat`
- `tests/mcp/test_spend_window.py::test_history_blocks_for_the_window_after_a_run_ends`
- `tests/mcp/test_spend_tools.py::test_history_off_guards_in_memory`
- `tests/application/test_generate_guards.py::test_guard_check_runs_while_generation_lock_is_held`
- `tests/application/test_generate_guards.py::test_history_off_refuses_cap_but_silently_skips_duplicate_guard`

**Not enforced:** with `MUSECTL_HISTORY=off` there is no record, so the command-line duplicate
guard is silently absent (and `MUSECTL_MAX_GENERATIONS` is refused), while the MCP guard lasts only
as long as its process. No code reads the chat to reconcile a run
([#45](https://github.com/ffroliva/musectl/issues/45)).

## Rule 10: Docs are part of the engine

Measured and unmeasured claims, known issues, roadmap and changelog stay consistent, because users
and agents decide what to spend from them.

**Mechanism:** the documentation checks in CI, and the release checklist step that refreshes the
published descriptions ([RELEASE.md](https://github.com/ffroliva/musectl/blob/main/RELEASE.md)).

- `tests/docs/test_doc_drift.py::test_resolved_known_issues_name_a_released_version`
- `tests/docs/test_doc_drift.py::test_open_known_issues_are_not_fixed`
- `tests/docs/test_doc_drift.py::test_roadmap_names_only_unfinished_work`
- `tests/docs/test_doc_drift.py::test_no_page_states_a_fixed_clip_length`
- `tests/docs/test_doc_drift.py::test_every_problem_kind_is_documented_with_its_exit_code`
- `tests/docs/test_doc_drift.py::test_usage_names_every_command_and_option`
- `tests/docs/test_doc_drift.py::test_documented_command_lines_parse`
- `tests/docs/test_engine_rules.py::test_every_named_test_exists`

**Not enforced:** whether a claim is measured is judged in review, and the refresh of the PyPI and
registry descriptions is a manual step ([#45](https://github.com/ffroliva/musectl/issues/45)).

## Related issues

| Issue | Rules |
|---|---|
| [#37](https://github.com/ffroliva/musectl/issues/37) Never report success on an ambiguous result match | 1 |
| [#38](https://github.com/ffroliva/musectl/issues/38) Type refusals, exhausted quota and account limits | 5 |
| [#39](https://github.com/ffroliva/musectl/issues/39) Verify the first run on macOS and Linux | 5, 10 |
| [#40](https://github.com/ffroliva/musectl/issues/40) Make telemetry opt-in everywhere | 8 |
| [#41](https://github.com/ffroliva/musectl/issues/41) Make MCP generation tools opt-in | 3, 6 |
| [#42](https://github.com/ffroliva/musectl/issues/42) Treat returned content as untrusted | 7 |
| [#43](https://github.com/ffroliva/musectl/issues/43) Add a security policy and issue forms | 8 |
| [#44](https://github.com/ffroliva/musectl/issues/44) Check known issues, roadmap and changelog | 10 |
| [#46](https://github.com/ffroliva/musectl/issues/46) Spike: HTTP transport for read operations | 1, 2, 9 |
