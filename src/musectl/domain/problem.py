"""RFC 9457 problem details: every failure musectl reports has this shape.

Each factory fixes the status, the exit code and whether a retry is safe, so a
raise site supplies only the detail. Exit codes follow gflow's stable core
(gflow-cli docs/ERRORS.md). Nothing after the prompt is sent is retryable.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from musectl.domain.conversation import ConversationId
    from musectl.domain.history import RunRecord

PROBLEM_BASE = "https://github.com/ffroliva/musectl/blob/main/docs/problems.md#"

_CHECK_CHAT = (
    "The prompt may have been sent. Check the muse.ai chat before running again."
)
NO_CHAT_DETAIL = (
    "no chat box: the saved session may have expired, "
    "the page may be slow to load, or Muse changed its page"
)
# The Noise transport opens no page, so its cause names only the session.
NO_SESSION_DETAIL = (
    "the saved Muse session is missing, cannot be read, or is no longer accepted"
)


@dataclass(frozen=True)
class ProblemDetails:
    type: str
    title: str
    status: int
    detail: str
    retryable: bool
    remediation: str
    exit_code: int

    def to_dict(self) -> dict[str, object]:
        """The object as printed; ``docs`` is the command that explains it offline."""
        return {**asdict(self), "docs": f"musectl docs {self.type.rpartition('#')[2]}"}


class MuseProblem(Exception):
    def __init__(self, problem: ProblemDetails, http_status: int | None = None) -> None:
        super().__init__(problem.detail)
        self.problem = problem
        self.http_status = http_status  # of the reply that Muse refused with
        self.run: RunRecord | None = None  # the generation that ended with it
        self.chat: ConversationId | None = None  # the side chat its prompt went to


class NotSent(MuseProblem):
    """A failure known to have occurred before a request was dispatched."""


class LimitRefused(NotSent):
    """The person's limits, or the record they count, stopped the run before it was sent.

    Only the person may lift it, so an agent never gets the ``remediation``.
    """


class RequestFailed(MuseProblem):
    """A failure of one request; the connection that carried it still works."""


@dataclass(frozen=True)
class ProblemKind:
    """One class of failure; calling it with a detail builds the exception."""

    slug: str
    title: str
    status: int
    exit_code: int
    retryable: bool
    remediation: str

    def __call__(self, detail: str) -> MuseProblem:
        return self._problem(detail, MuseProblem)

    def not_sent(self, detail: str) -> NotSent:
        return self._problem(detail, NotSent)

    def refused(self, detail: str, **changes: str) -> LimitRefused:
        problem = self._problem(detail, LimitRefused)
        problem.problem = replace(problem.problem, **changes)  # type: ignore[arg-type]
        return problem

    def _problem[P: MuseProblem](self, detail: str, cls: type[P]) -> P:
        return cls(
            ProblemDetails(
                PROBLEM_BASE + self.slug,
                self.title,
                self.status,
                detail,
                self.retryable,
                self.remediation,
                self.exit_code,
            )
        )


# Nothing was sent to Muse, except that `chat delete` ends as busy when Muse refuses.
invalid_input = ProblemKind(
    "invalid-input",
    "Invalid input",
    400,
    2,
    False,
    "Fix the command or the script and run it again.",
)
not_logged_in = ProblemKind(
    "not-logged-in",
    "Not logged in to Muse",
    401,
    3,
    False,
    "Run `musectl auth login`.",
)
busy = ProblemKind(
    "busy",
    "Something else is using musectl or the chat",
    409,
    11,
    True,
    "Wait for it to finish, then run the command again.",
)
login_timeout = ProblemKind(
    "login-timeout",
    "Sign-in was not completed in time",
    408,
    12,
    True,
    "Run `musectl auth login` again and finish signing in.",
)
network = ProblemKind(
    "network",
    "Muse could not be reached",
    503,
    42,
    True,
    "Check the connection and run the command again.",
)
page_changed = ProblemKind(
    "page-changed",
    "Muse's page did not look as expected",
    502,
    43,
    False,
    "Muse may have changed its page. Report this with the detail.",
)
rate_limited = ProblemKind(
    "rate-limited",
    "Muse limited the requests",
    429,
    42,
    True,
    "Wait a few minutes, then run the command again.",
)
usage_unavailable = ProblemKind(
    "usage-unavailable",
    "Muse usage could not be read",
    502,
    43,
    True,
    "Run the command again; if it repeats, Muse changed its Settings page.",
)

# The prompt was, or may have been, sent.
submit_unconfirmed = ProblemKind(
    "submit-unconfirmed",
    "Muse did not confirm the prompt",
    504,
    44,
    False,
    _CHECK_CHAT + " Quota may have been spent.",
)
ambiguous_result = ProblemKind(
    "ambiguous-result",
    "The result could not be attributed to the accepted prompt",
    409,
    44,
    False,
    "Quota may have been spent. Check the muse.ai chat before submitting again.",
)
generation_timeout = ProblemKind(
    "generation-timeout",
    "Muse did not finish in time",
    504,
    44,
    False,
    _CHECK_CHAT,
)
no_media = ProblemKind(
    "no-media",
    "Muse replied without the media",
    502,
    43,
    False,
    "Muse may have refused the prompt, or the quota may be used up. "
    "Read Muse's reply, check `musectl credits`, and check the chat.",
)
quota_exhausted = ProblemKind(
    "quota-exhausted",
    "A generation limit of muse.ai is reached",
    429,
    47,
    False,
    "Run again after the limit resets; the detail gives the time if Muse shows one. "
    "If the prompt was sent, check the chat first. `musectl credits` shows the plan quota, not a media limit.",
)
capture_failed = ProblemKind(
    "capture-failed",
    "The result could not be downloaded",
    502,
    43,
    False,
    "The result is in the muse.ai chat; save it from there.",
)
output_mismatch = ProblemKind(
    "output-mismatch",
    "The result does not match the request",
    502,
    43,
    False,
    "The file was saved; inspect it before using it.",
)

browser_unavailable = ProblemKind(
    "browser-unavailable",
    "The browser could not be started",
    500,
    24,
    False,
    "Run `uvx --from playwright==1.65.3 playwright install chromium`, then try again. "
    "If Chromium is installed, close other browser windows opened by musectl: "
    "a profile in use also ends here.",
)
interrupted = ProblemKind(
    "interrupted",
    "Interrupted",
    499,
    130,
    False,
    "If this was a generation command, the prompt may have been sent: check the "
    "muse.ai chat before running again. If it changes something in Muse, the "
    "change may have been applied: check it first, a task with `musectl tasks list` or a chat with `musectl chat list`.",
)
unexpected = ProblemKind(
    "unexpected",
    "Unexpected error",
    500,
    1,
    False,
    "Check the muse.ai chat, then report this with the detail.",
)

duplicate_prompt = ProblemKind(
    "duplicate-prompt",
    "Prompt recently submitted",
    409,
    2,
    False,
    "Check the muse.ai chat and `musectl history list` before submitting again.",
)
spend_limit = ProblemKind(
    "spend-limit",
    "MCP generation limit reached",
    429,
    2,
    False,
    "Do not try again. Ask the person whether to restart the server with a new limit.",
)
protocol_changed = ProblemKind(
    "protocol-changed",
    "Muse's service replied in an unexpected form",
    502,
    43,
    False,
    "Muse may have changed its service. Report this with the detail; `auth status` still runs with `--transport browser`.",
)
not_found = ProblemKind(
    "not-found",
    "The conversation, file or item does not exist",
    404,
    2,
    False,
    "If the command named an id, check it with the matching `list` command, such as `musectl chat list` for a conversation; if the detail names HTTP status 501, the account may not have this feature; otherwise Muse may have moved a route, so report this with the detail.",
)
write_unconfirmed = ProblemKind(
    "write-unconfirmed",
    "Muse did not confirm the change",
    504,
    44,
    False,
    "The change may have been applied. Check it before running again: `musectl settings show` for an account setting, `musectl tasks list` for a task, `musectl chat list` for a chat, or the muse.ai Library for a file.",
)

timings_unmatched = ProblemKind(
    "timings-unmatched",
    "Audio words did not match the script",
    502,
    43,
    False,
    "The audio was saved. No command aligns a saved file again, and another run spends quota. "
    "Languages written without spaces between words are not supported.",
)
timings_failed = ProblemKind(
    "timings-failed",
    "The audio was saved without word timings",
    500,
    43,
    False,
    "The audio was saved. No command aligns a saved file again, and another run spends quota.",
)
timings_model_download = ProblemKind(
    "timings-model-download",
    "The word timing model could not be downloaded",
    503,
    42,
    True,
    "Check the connection and run `musectl voice timings-model` again.",
)
timings_unavailable = ProblemKind(
    "timings-unavailable",
    "Word timing support is unavailable",
    400,
    2,
    False,
    "Install `musectl[timings]` and run `musectl voice timings-model`.",
)
update_failed = ProblemKind(
    "update-failed",
    "musectl could not be updated",
    500,
    1,
    False,
    "Close every running musectl, MCP servers included, then repeat "
    "the `uv tool install` command of this copy, extras included, with `--reinstall`.",
)

ALL_KINDS: tuple[ProblemKind, ...] = (
    invalid_input,
    not_logged_in,
    busy,
    login_timeout,
    network,
    rate_limited,
    page_changed,
    usage_unavailable,
    submit_unconfirmed,
    ambiguous_result,
    generation_timeout,
    no_media,
    quota_exhausted,
    capture_failed,
    output_mismatch,
    browser_unavailable,
    interrupted,
    unexpected,
    duplicate_prompt,
    spend_limit,
    protocol_changed,
    not_found,
    write_unconfirmed,
    timings_unmatched,
    timings_failed,
    timings_model_download,
    timings_unavailable,
    update_failed,
)
