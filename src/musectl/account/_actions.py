"""The changes. A change is sent at most once, and only a read-back counts as success."""

from __future__ import annotations

from collections.abc import Callable

from musectl.account._model import ItemId, Task
from musectl.account._reads import AccountPort
from musectl.domain.problem import (
    MuseProblem,
    NotSent,
    invalid_input,
    not_found,
    protocol_changed,
    write_unconfirmed,
)


async def set_task_enabled(
    port: AccountPort, task: str, enabled: bool, confirm: Callable[[Task], None]
) -> tuple[Task, bool]:
    """Resume or pause the task; also returns whether a change was sent.

    ``confirm`` raises to refuse. Once the change may have left, only the wanted state read
    back is a success; anything else is ``write-unconfirmed``.
    """
    wanted = ItemId.parse(task)
    before = _only(await port.tasks(), wanted)
    if before.enabled is None:
        raise protocol_changed("Muse does not say whether the task is enabled")
    if before.enabled is enabled:
        return before, False
    if not enabled and before.pausable is False:
        raise invalid_input("Muse says that this task cannot be paused")
    confirm(before)
    failure = ""
    try:
        await port.send_task_enabled(wanted, enabled)
    except NotSent:
        raise
    except MuseProblem as error:
        failure = f"; the request ended with: {error.problem.detail}"
    return await _read_back(port, wanted, enabled, failure), True


async def _read_back(
    port: AccountPort, wanted: ItemId, enabled: bool, failure: str
) -> Task:
    """The task in the wanted state; no failure of this read says that nothing was sent."""
    try:
        after = _only(await port.tasks(), wanted)
    except MuseProblem as error:
        raise write_unconfirmed(
            f"the task could not be read back: {error.problem.detail}{failure}"
        ) from error
    if after.enabled is not enabled:
        state = "enabled" if enabled else "disabled"
        raise write_unconfirmed(f"Muse does not list the task as {state}{failure}")
    return after


def _only(tasks: tuple[Task, ...], wanted: ItemId) -> Task:
    found = [task for task in tasks if task.id == wanted.value]
    if not found:
        raise not_found("Muse lists no scheduled task with this id")
    if len(found) > 1:
        raise protocol_changed("Muse lists more than one task with this id")
    return found[0]
