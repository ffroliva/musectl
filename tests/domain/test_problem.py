import re
import shlex
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from musectl.cli import _UsageError, build_parser
from musectl.domain.problem import (
    ALL_KINDS,
    NO_CHAT_DETAIL,
    PROBLEM_BASE,
    NotSent,
    browser_unavailable,
    interrupted,
    not_found,
    protocol_changed,
    write_unconfirmed,
)

DOC = Path(__file__).parents[2] / "docs" / "problems.md"
AFTER_SUBMIT = {
    "submit-unconfirmed",
    "ambiguous-result",
    "generation-timeout",
    "no-media",
    "quota-exhausted",
    "capture-failed",
    "output-mismatch",
}


def test_every_problem_type_link_has_a_heading():
    headings = {
        line.removeprefix("## ").strip()
        for line in DOC.read_text(encoding="utf-8").splitlines()
        if line.startswith("## ")
    }

    assert {kind.slug for kind in ALL_KINDS} <= headings


def test_nothing_after_the_prompt_is_sent_is_retryable():
    retryable = {kind.slug for kind in ALL_KINDS if kind.retryable}

    assert not retryable & AFTER_SUBMIT


def test_a_kind_builds_a_problem_with_its_fixed_members():
    kind = ALL_KINDS[0]

    problem = kind("why").problem

    assert problem.type == PROBLEM_BASE + kind.slug
    assert (problem.detail, problem.exit_code) == ("why", kind.exit_code)
    assert problem.to_dict()["detail"] == "why"


def test_new_kinds_and_not_sent():
    assert [
        (k.slug, k.title, k.status, k.exit_code, k.retryable)
        for k in (protocol_changed, not_found, write_unconfirmed)
    ] == [
        (
            "protocol-changed",
            "Muse's service replied in an unexpected form",
            502,
            43,
            False,
        ),
        ("not-found", "The conversation, file or item does not exist", 404, 2, False),
        ("write-unconfirmed", "Muse did not confirm the change", 504, 44, False),
    ]
    exc = protocol_changed.not_sent("detail")
    assert isinstance(exc, NotSent)
    assert exc.problem.type == protocol_changed("detail").problem.type


def test_a_missing_browser_has_its_own_exit_code():
    assert browser_unavailable.exit_code == 24
    assert "close other browser windows" in browser_unavailable.remediation


def test_the_documented_exit_codes_match_the_kinds():
    text = DOC.read_text(encoding="utf-8")
    for kind in ALL_KINDS:
        section = text.split(f"\n## {kind.slug}\n")[1]
        assert section.startswith(f"**Exit:** {kind.exit_code}."), kind.slug
        assert f"\n| {kind.exit_code} |" in text, kind.slug


def test_interrupted_remediation_is_conditional_on_generation():
    remediation = interrupted.remediation.lower()
    assert "if " in remediation
    assert "generation" in remediation
    assert "chat" in remediation

    section = (
        DOC.read_text(encoding="utf-8")
        .split("\n## interrupted\n")[1]
        .split("\n## ")[0]
        .lower()
    )
    assert "if " in section
    assert "generation" in section
    assert "chat" in section


def test_generation_failure_docs_keep_chat_check_before_retry():
    text = DOC.read_text(encoding="utf-8")
    for slug in ("generation-timeout", "capture-failed", "interrupted"):
        section = text.split(f"\n## {slug}\n")[1].split("\n## ")[0].lower()
        assert "check the muse.ai chat" in section
        assert "before running again" in section


def test_problem_kinds_contract_and_frozen_objects():
    expected = {
        "invalid-input": (
            "Invalid input",
            400,
            2,
            False,
            "Fix the command or the script and run it again.",
        ),
        "not-logged-in": (
            "Not logged in to Muse",
            401,
            3,
            False,
            "Run `musectl auth login`.",
        ),
        "busy": (
            "Something else is using musectl or the chat",
            409,
            11,
            True,
            "Wait for it to finish, then run the command again.",
        ),
        "login-timeout": (
            "Sign-in was not completed in time",
            408,
            12,
            True,
            "Run `musectl auth login` again and finish signing in.",
        ),
        "network": (
            "Muse could not be reached",
            503,
            42,
            True,
            "Check the connection and run the command again.",
        ),
        "page-changed": (
            "Muse's page did not look as expected",
            502,
            43,
            False,
            "Muse may have changed its page. Report this with the detail.",
        ),
        "usage-unavailable": (
            "Muse usage could not be read",
            502,
            43,
            True,
            "Run the command again; if it repeats, Muse changed its Settings page.",
        ),
        "submit-unconfirmed": (
            "Muse did not confirm the prompt",
            504,
            44,
            False,
            (
                "The prompt may have been sent. Check the muse.ai chat before running again. "
                "Quota may have been spent."
            ),
        ),
        "ambiguous-result": (
            "The result could not be attributed to the accepted prompt",
            409,
            44,
            False,
            "Quota may have been spent. Check the muse.ai chat before submitting again.",
        ),
        "generation-timeout": (
            "Muse did not finish in time",
            504,
            44,
            False,
            "The prompt may have been sent. Check the muse.ai chat before running again.",
        ),
        "no-media": (
            "Muse replied without the media",
            502,
            43,
            False,
            (
                "Muse may have refused the prompt, or the quota may be used up. "
                "Read Muse's reply, check `musectl credits`, and check the chat."
            ),
        ),
        "quota-exhausted": (
            "A generation limit of muse.ai is reached",
            429,
            47,
            False,
            (
                "Run again after the limit resets; the detail gives the time if Muse shows one. "
                "If the prompt was sent, check the chat first. "
                "`musectl credits` shows the plan quota, "
                "not a media limit."
            ),
        ),
        "capture-failed": (
            "The result could not be downloaded",
            502,
            43,
            False,
            "The result is in the muse.ai chat; save it from there.",
        ),
        "output-mismatch": (
            "The result does not match the request",
            502,
            43,
            False,
            "The file was saved; inspect it before using it.",
        ),
        "browser-unavailable": (
            "The browser could not be started",
            500,
            24,
            False,
            (
                "Run `uvx --from playwright==1.66.1 playwright install chromium`, then try again. "
                "If Chromium is installed, close other browser windows opened by musectl: "
                "a profile in use also ends here."
            ),
        ),
        "interrupted": (
            "Interrupted",
            499,
            130,
            False,
            (
                "If this was a generation command, the prompt may have been sent: check the "
                "muse.ai chat before running again. If it changes something in Muse, the "
                "change may have been applied: check it first, a task with `musectl tasks list` or a chat with `musectl chat list`."
            ),
        ),
        "unexpected": (
            "Unexpected error",
            500,
            1,
            False,
            "Check the muse.ai chat, then report this with the detail.",
        ),
        "duplicate-prompt": (
            "Prompt recently submitted",
            409,
            2,
            False,
            "Check the muse.ai chat and `musectl history list` before submitting again.",
        ),
        "spend-limit": (
            "MCP generation limit reached",
            429,
            2,
            False,
            "Do not try again. Ask the person whether to restart the server with a new limit.",
        ),
        "protocol-changed": (
            "Muse's service replied in an unexpected form",
            502,
            43,
            False,
            "Muse may have changed its service. Report this with the detail; `auth status` still runs with `--transport browser`.",
        ),
        "not-found": (
            "The conversation, file or item does not exist",
            404,
            2,
            False,
            "If the command named an id, check it with the matching `list` command, such as `musectl chat list` for a conversation; if the detail names HTTP status 501, the account may not have this feature; otherwise Muse may have moved a route, so report this with the detail.",
        ),
        "write-unconfirmed": (
            "Muse did not confirm the change",
            504,
            44,
            False,
            "The change may have been applied. Check it before running again: `musectl settings show` for an account setting, `musectl tasks list` for a task, `musectl chat list` for a chat, or the muse.ai Library for a file.",
        ),
        "timings-unmatched": (
            "Audio words did not match the script",
            502,
            43,
            False,
            "The audio was saved. No command aligns a saved file again, and another run spends quota. Languages written without spaces between words are not supported.",
        ),
        "timings-failed": (
            "The audio was saved without word timings",
            500,
            43,
            False,
            "The audio was saved. No command aligns a saved file again, and another run spends quota.",
        ),
        "timings-model-download": (
            "The word timing model could not be downloaded",
            503,
            42,
            True,
            "Check the connection and run `musectl voice timings-model` again.",
        ),
        "timings-unavailable": (
            "Word timing support is unavailable",
            400,
            2,
            False,
            "Install `musectl[timings]` and run `musectl voice timings-model`.",
        ),
        "update-failed": (
            "musectl could not be updated",
            500,
            1,
            False,
            "Close every running musectl, MCP servers included, then repeat "
            + "the `uv tool install` command of this copy, extras included, with `--reinstall`.",
        ),
        "rate-limited": (
            "Muse limited the requests",
            429,
            42,
            True,
            "Wait a few minutes, then run the command again.",
        ),
    }
    assert {
        k.slug: (k.title, k.status, k.exit_code, k.retryable, k.remediation)
        for k in ALL_KINDS
    } == expected
    assert NO_CHAT_DETAIL == (
        "no chat box: the saved session may have expired, "
        "the page may be slow to load, or Muse changed its page"
    )
    for obj, field in ((ALL_KINDS[0], "slug"), (ALL_KINDS[0]("why").problem, "detail")):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, "other")


def _named_commands(text: str) -> set[str]:
    return set(re.findall(r"`(musectl [^`]+)`", text))


def test_every_repair_names_a_command_that_exists(capsys):
    # A repair text that names a missing command sends the reader to a dead end.
    texts = [kind.remediation for kind in ALL_KINDS] + [DOC.read_text(encoding="utf-8")]
    commands = set().union(*(_named_commands(text) for text in texts))
    parser = build_parser()
    unknown = []
    for command in sorted(commands):
        try:
            parser.parse_args([*shlex.split(command)[1:], "--help"])
        except SystemExit as stop:
            if stop.code == 0:
                continue
        except _UsageError:
            pass
        unknown.append(command)
    capsys.readouterr()

    assert unknown == []
