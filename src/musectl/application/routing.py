"""Select and invoke an engine before dispatching a command."""

from collections.abc import Awaitable, Callable

from musectl.domain.problem import NotSent
from musectl.domain.transport import (
    FALLBACK_SLUGS,
    Capability,
    Engine,
    Transport,
    engines_for,
)


async def run_with_fallback[T](
    capability: Capability,
    transport: Transport,
    attempt: Callable[[Engine], Awaitable[T]],
    warn: Callable[[str], None],
) -> T:
    engines = engines_for(capability, transport)
    for index, engine in enumerate(engines):
        try:
            return await attempt(engine)
        except NotSent as exc:
            slug = exc.problem.type.rsplit("#", 1)[-1]
            if (
                transport != Transport.AUTO
                or index != 0
                or slug not in FALLBACK_SLUGS
                or index + 1 >= len(engines)
            ):
                raise
            warn(
                f"noise transport unavailable ({slug}: {exc.problem.detail}); "
                "using the browser"
            )
    raise AssertionError("engine list is empty")
