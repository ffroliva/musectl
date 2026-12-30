import asyncio
from typing import cast

import pytest

from musectl.adapters.noise.mapping import Effect, Flow
from musectl.adapters.noise.rpc import ROUTES, Route, RpcResult, call, follow
from musectl.adapters.noise.wire import AppRequest, BodyChunk
from musectl.domain.problem import MuseProblem, NotSent, protocol_changed
from tests.noise.fake_hatch import ndjson


def test_routes_classify_spend_and_mutations() -> None:
    assert ROUTES["stream"].effect == Effect.SPEND
    assert all(
        ROUTES[name].effect == Effect.MUTATE
        for name in ("fs_write", "fs_mkdir", "fs_rename", "fs_delete")
    )
    assert all(
        route.effect == Effect.READ
        for route in ROUTES.values()
        if route.effect not in (Effect.SPEND, Effect.MUTATE)
    )


def test_get_params_are_query_encoded(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            result = await call(
                conn, Route("GET", "/model", Effect.READ), {"name": "two words"}
            )
            assert result.status == 200
            assert fake_hatch.received[0].path == "/model?name=two+words"

    asyncio.run(run())


def test_a_reply_that_no_parser_reads_is_a_changed_protocol() -> None:
    too_long = b"9" * 5000  # json.loads raises a plain ValueError
    result = RpcResult(200, (), too_long)
    with pytest.raises(MuseProblem) as raised:
        result.json()
    assert raised.value.problem.type.endswith(protocol_changed.slug)


def test_post_params_are_compact_json(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            await call(
                conn, Route("POST", "/api/ping", Effect.READ), {"a": 1, "b": "é"}
            )
            assert fake_hatch.received[0].body == '{"a":1,"b":"é"}'.encode()

    asyncio.run(run())


def test_body_limit_is_enforced(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            try:
                await call(conn, Route("GET", "/model", Effect.READ), max_bytes=1)
            except MuseProblem as error:
                assert error.problem.type.endswith("protocol-changed")
            else:
                raise AssertionError("body limit was not enforced")

    asyncio.run(run())


def test_follow_yields_ndjson_with_unterminated_final_line(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        fake_hatch.routes[("POST", "/chat/subscribe")] = lambda _: [
            b'{"a":1}\n',
            b'{"b":2}',
        ]
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            result = [item async for item in follow(conn, ROUTES["subscribe"])]
            assert result == [{"a": 1}, {"b": 2}]

    asyncio.run(run())


def test_follow_bad_json_is_protocol_changed(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        fake_hatch.routes[("POST", "/chat/subscribe")] = lambda _: [b"not json"]
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            try:
                _ = [item async for item in follow(conn, ROUTES["subscribe"])]
            except MuseProblem as error:
                assert error.problem.type.endswith("protocol-changed")
            else:
                raise AssertionError("invalid JSON was accepted")

    asyncio.run(run())


def test_rpc_result_json_and_ok_validate_response() -> None:
    result = RpcResult(200, (), b'{"ok":true}')
    assert result.json() == {"ok": True}
    assert result.ok(Flow(), Route("GET", "/model", Effect.READ)) is result
    try:
        RpcResult(200, (), b"bad").json()
    except MuseProblem as error:
        assert error.problem.type.endswith(protocol_changed.slug)
    else:
        raise AssertionError("invalid JSON was accepted")
    try:
        RpcResult(404, (), b"").ok(Flow(), Route("GET", "/model", Effect.READ))
    except MuseProblem as error:
        assert error.problem.type.endswith("not-found")
    else:
        raise AssertionError("error status was accepted")


def test_call_concatenates_body_chunks(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        fake_hatch.routes[("GET", "/model")] = lambda _: [b"a", b"b"]
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            result = await call(conn, Route("GET", "/model", Effect.READ))
            assert result.body == b"ab"

    asyncio.run(run())


def _trickled(fake_hatch, route: Route) -> RpcResult | MuseProblem:
    """The outcome of a reply that takes over 0.5 s, read with a limit of 0.3 s."""
    from musectl.adapters.noise.connection import HatchConnection

    fake_hatch.gap_s = 0.02
    fake_hatch.routes[(route.verb, route.path)] = lambda _: [b"x"] * 25

    async def run() -> RpcResult | MuseProblem:
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            try:
                return await call(conn, route, timeout_s=0.3)
            except MuseProblem as error:
                return error

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("name", "slug"), [("sessions", "network"), ("fs_write", "write-unconfirmed")]
)
def test_a_trickled_json_reply_ends_at_the_total_limit(fake_hatch, name, slug) -> None:
    outcome = _trickled(fake_hatch, ROUTES[name])
    assert isinstance(outcome, MuseProblem)
    assert outcome.problem.type.endswith(f"#{slug}")
    assert not isinstance(outcome, NotSent)
    assert len(fake_hatch.received) == 1


def test_a_large_reply_on_a_slow_connection_is_read_to_its_end(fake_hatch) -> None:
    fake_hatch.gap_s = 0.05
    route = ROUTES["sessions"]
    fake_hatch.routes[(route.verb, route.path)] = lambda _: [bytes(8 * 1024)] * 12

    async def run() -> RpcResult:
        from musectl.adapters.noise.connection import HatchConnection

        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            return await call(conn, route, timeout_s=0.3)

    assert len(asyncio.run(run()).body) == 96 * 1024


def test_a_reply_that_arrived_before_the_limit_is_not_lost() -> None:
    from musectl.adapters.noise.connection import (
        HatchConnection,
        StreamHandle,
        _Stream,
    )

    async def run() -> object:
        stream = _Stream(Effect.READ)
        stream.queue.put_nowait(BodyChunk(b"done", True))
        handle = StreamHandle(cast(HatchConnection, None), 1, stream)
        return await handle.next_event(-0.1)

    assert asyncio.run(run()) == BodyChunk(b"done", True)


def test_a_trickled_file_is_read_to_its_end(fake_hatch) -> None:
    outcome = _trickled(fake_hatch, ROUTES["fs_raw"])
    assert isinstance(outcome, RpcResult)
    assert outcome.body == b"x" * 25


def test_follow_ignores_empty_lines_and_maps_http_errors(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        fake_hatch.routes[("POST", "/chat/subscribe")] = lambda _: [b'\n{"a":1}\n']
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            assert [item async for item in follow(conn, ROUTES["subscribe"])] == [
                {"a": 1}
            ]

        fake_hatch.routes[("POST", "/chat/subscribe")] = lambda _: (404, b"missing")
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            try:
                _ = [item async for item in follow(conn, ROUTES["subscribe"])]
            except MuseProblem as error:
                assert error.problem.type.endswith("not-found")
            else:
                raise AssertionError("HTTP error was accepted")

    asyncio.run(run())


def test_route_effects_cover_every_route() -> None:
    expected = {
        "fs_write",
        "fs_mkdir",
        "fs_rename",
        "fs_delete",
        "task_change",
        "session_delete",
    }
    assert {
        name for name, route in ROUTES.items() if route.effect == Effect.MUTATE
    } == expected
    assert {name for name, route in ROUTES.items() if route.effect == Effect.SPEND} == {
        "stream"
    }
    assert all(
        route.effect == Effect.READ
        for name, route in ROUTES.items()
        if name not in expected | {"stream"}
    )


def test_fake_ndjson_helper_handles_terminated_and_open_final_line() -> None:
    assert ndjson([{"a": 1}]) == [b'{"a":1}\n']
    assert ndjson([{"a": 1}], end=False) == [b'{"a":1}']


def test_invalid_post_params_are_rejected_before_dispatch(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection
        from musectl.domain.problem import NotSent

        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            try:
                await call(
                    conn, Route("POST", "/write", Effect.MUTATE), {"v": object()}
                )
            except NotSent as error:
                assert error.problem.type.endswith("invalid-input")
            else:
                raise AssertionError("non-JSON input was sent")

    asyncio.run(run())


def test_invalid_follow_params_are_rejected_before_dispatch(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection
        from musectl.domain.problem import NotSent

        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            try:
                _ = [
                    item
                    async for item in follow(conn, ROUTES["subscribe"], {"v": object()})
                ]
            except NotSent as error:
                assert error.problem.type.endswith("invalid-input")
            else:
                raise AssertionError("non-JSON input was sent")
            assert fake_hatch.received == []

    asyncio.run(run())


def test_negative_response_limit_is_rejected_before_dispatch(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection
        from musectl.domain.problem import NotSent

        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            try:
                await call(conn, ROUTES["model"], max_bytes=-1)
            except NotSent as error:
                assert error.problem.type.endswith("invalid-input")
            else:
                raise AssertionError("negative body limit was accepted")

    asyncio.run(run())


def test_follow_rejects_non_object_json(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        fake_hatch.routes[("POST", "/chat/subscribe")] = lambda _: [b"[]"]
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            try:
                _ = [item async for item in follow(conn, ROUTES["subscribe"])]
            except MuseProblem as error:
                assert error.problem.type.endswith("protocol-changed")
            else:
                raise AssertionError("non-object JSON was accepted")

    asyncio.run(run())


def test_follow_line_buffer_limit() -> None:
    class Handle:
        def discard(self) -> None: ...

        async def next_event(self, _timeout):
            return BodyChunk(b"x" * (16 * 1024 * 1024 + 1), True)

    class FakeConnection:
        _flow = Flow()

        async def send(self, _request: AppRequest, _effect: Effect):
            return Handle()

    async def run() -> None:
        from musectl.adapters.noise.connection import HatchConnection

        fake = cast(HatchConnection, FakeConnection())
        try:
            _ = [item async for item in follow(fake, ROUTES["subscribe"])]
        except MuseProblem as error:
            assert error.problem.type.endswith("protocol-changed")
        else:
            raise AssertionError("oversize NDJSON line was accepted")

    asyncio.run(run())
