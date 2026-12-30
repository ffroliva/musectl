import asyncio
import contextlib
import logging
import uuid
from typing import Any, cast

import pytest

from musectl.adapters.noise.connection import Endpoint, HatchConnection
from musectl.adapters.noise.mapping import Effect, Flow
from musectl.adapters.noise.rpc import ROUTES
from musectl.adapters.noise.secret import Secret
from musectl.adapters.noise.wire import (
    AppRequest,
    AppResponse,
    Header,
    decode_request_envelope,
    encode_request_envelope,
)
from musectl.domain.problem import MuseProblem


def test_handshake_and_one_request(fake_hatch) -> None:
    async def run() -> None:
        async with await HatchConnection.open(
            {"vm_id": "vm", "auth_token": Secret(fake_hatch.canary)},
            flow=Flow(),
            endpoint=fake_hatch.endpoint,
        ) as conn:
            handle = await conn.send(
                AppRequest("POST", "/api/ping", body=b"{}"), Effect.READ
            )
            event = await handle.next_event(1)
            assert isinstance(event, AppResponse)
            assert event.status == 200
            assert fake_hatch.query["auth_token"] == fake_hatch.canary
            request = fake_hatch.received[0]
            assert Header("x-app-id", "hatch-web") in request.headers
            assert Header("Accept-Language", "en-US") in request.headers
            assert Header("Content-Type", "application/json") in request.headers
            request_id = next(
                h.value for h in request.headers if h.key == "x-request-id"
            )
            assert str(uuid.UUID(request_id)) == request_id

    asyncio.run(run())


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_upgrade_is_not_logged_in(fake_hatch, status) -> None:
    async def run() -> None:
        fake_hatch.upgrade_status = status
        flow_arg = Flow()
        with pytest.raises(MuseProblem) as caught:
            await HatchConnection.open(
                {"auth_token": "x"}, flow=flow_arg, endpoint=fake_hatch.endpoint
            )
        assert caught.value.problem.type.endswith("not-logged-in")

    asyncio.run(run())


def test_upgrade_503_is_network(fake_hatch) -> None:
    async def run() -> None:
        fake_hatch.upgrade_status = 503
        flow_arg = Flow()
        with pytest.raises(MuseProblem) as caught:
            await HatchConnection.open({}, flow=flow_arg, endpoint=fake_hatch.endpoint)
        assert caught.value.problem.type.endswith("network")

    asyncio.run(run())


def test_upgrade_429_is_rate_limited_and_not_sent(fake_hatch) -> None:
    from musectl.domain.problem import NotSent

    async def run() -> None:
        fake_hatch.upgrade_status = 429
        flow = Flow()
        with pytest.raises(NotSent) as caught:
            await HatchConnection.open({}, flow=flow, endpoint=fake_hatch.endpoint)
        assert caught.value.problem.type.endswith("#rate-limited")

    asyncio.run(run())


def test_refused_port_is_network_and_not_sent() -> None:
    async def run() -> None:
        from musectl.domain.problem import NotSent

        flow_arg = Flow()
        endpoint_arg = Endpoint("ws", "127.0.0.1:1")
        with pytest.raises(NotSent) as caught:
            await HatchConnection.open({}, flow=flow_arg, endpoint=endpoint_arg)
        assert caught.value.problem.type.endswith("network")

    asyncio.run(run())


def test_handshake_failures_are_not_sent(fake_hatch) -> None:
    async def run() -> None:
        from musectl.domain.problem import NotSent

        fake_hatch.malformed_handshake = True
        flow_arg = Flow()
        with pytest.raises(NotSent) as caught:
            await HatchConnection.open({}, flow=flow_arg, endpoint=fake_hatch.endpoint)
        assert caught.value.problem.type.endswith("protocol-changed")

    asyncio.run(run())


def test_open_timeout_is_not_sent(fake_hatch) -> None:
    async def run() -> None:
        from musectl.domain.problem import NotSent

        flow_arg = Flow()
        with pytest.raises(NotSent) as caught:
            await HatchConnection.open(
                {}, flow=flow_arg, endpoint=fake_hatch.endpoint, timeout_s=0
            )
        assert caught.value.problem.type.endswith("network")

    asyncio.run(run())


def test_cancelling_a_silent_handshake_returns_at_once() -> None:
    from websockets.utils import accept_key

    async def run() -> float:
        upgraded = asyncio.Event()

        async def accept_then_say_nothing(reader, writer) -> None:
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            key = next(
                line.split(": ", 1)[1]
                for line in head.split("\r\n")
                if line.lower().startswith("sec-websocket-key:")
            )
            writer.write(
                "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n".encode()
            )
            await reader.read(1)  # the client's first handshake message
            upgraded.set()
            with contextlib.suppress(ConnectionError):
                while await reader.read(1024):
                    pass
            writer.close()

        server = await asyncio.start_server(accept_then_say_nothing, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        opening = asyncio.create_task(
            HatchConnection.open(
                {}, flow=Flow(), endpoint=Endpoint("ws", f"127.0.0.1:{port}")
            )
        )
        await asyncio.wait_for(upgraded.wait(), 5)
        started = asyncio.get_running_loop().time()
        opening.cancel()
        with pytest.raises(asyncio.CancelledError):
            await opening
        server.close()
        return asyncio.get_running_loop().time() - started

    assert asyncio.run(run()) < 1


def test_open_keyboard_interrupt_is_mapped(monkeypatch) -> None:
    import websockets

    from musectl.domain.problem import MuseProblem

    async def fail(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(websockets, "connect", fail)

    async def run() -> None:
        flow_arg = Flow()
        with pytest.raises(MuseProblem) as caught:
            await HatchConnection.open({}, flow=flow_arg)
        assert caught.value.problem.type.endswith("interrupted")

    asyncio.run(run())


def test_websockets_logger_is_silent(fake_hatch, caplog) -> None:
    logger = logging.getLogger("musectl.noise.websocket")
    logger.addHandler(caplog.handler)

    async def run() -> None:
        caplog.set_level(logging.DEBUG, logger="musectl.noise.websocket")
        async with await HatchConnection.open(
            {"auth_token": Secret(fake_hatch.canary)},
            flow=Flow(),
            endpoint=fake_hatch.endpoint,
        ) as conn:
            await conn.send(AppRequest("GET", "/model"), Effect.READ)
            await conn.close()

    try:
        asyncio.run(run())
    finally:
        logger.removeHandler(caplog.handler)
    assert fake_hatch.canary not in caplog.text
    assert "/v1/noise?" not in caplog.text


def test_spend_marks_flow_before_send(fake_hatch) -> None:
    async def run() -> None:
        flow = Flow()
        async with await HatchConnection.open(
            {}, flow=flow, endpoint=fake_hatch.endpoint
        ) as conn:

            async def fail(_message):
                raise OSError("private socket detail")

            conn._ws.send = fail
            app_request_arg = AppRequest("POST", "/chat/stream")
            with pytest.raises(MuseProblem) as caught:
                await conn.send(app_request_arg, Effect.SPEND)
            assert flow.dispatched_effect == Effect.SPEND
            assert caught.value.problem.type.endswith("submit-unconfirmed")

    asyncio.run(run())


def test_oversize_request_is_refused_before_dispatch(fake_hatch) -> None:
    async def run() -> None:
        from musectl.adapters.noise.wire import MAX_MESSAGE
        from musectl.domain.problem import NotSent

        flow = Flow()
        async with await HatchConnection.open(
            {}, flow=flow, endpoint=fake_hatch.endpoint
        ) as conn:
            app_request_arg = AppRequest(
                "POST", "/chat/stream", body=b"x" * (MAX_MESSAGE + 1)
            )
            with pytest.raises(NotSent):
                await conn.send(
                    app_request_arg,
                    Effect.SPEND,
                )
            assert flow.dispatched_effect is None
            assert fake_hatch.received == []

    asyncio.run(run())


def test_send_timeout_maps_to_unconfirmed(fake_hatch) -> None:
    async def run() -> None:
        flow = Flow()
        async with await HatchConnection.open(
            {}, flow=flow, endpoint=fake_hatch.endpoint
        ) as conn:

            async def fail(_message):
                raise TimeoutError

            conn._ws.send = fail
            app_request_arg = AppRequest("POST", "/chat/stream")
            with pytest.raises(MuseProblem) as caught:
                await conn.send(app_request_arg, Effect.SPEND)
            assert caught.value.problem.type.endswith("submit-unconfirmed")

    asyncio.run(run())


def test_send_keyboard_interrupt_is_mapped(fake_hatch) -> None:
    async def run() -> None:
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:

            async def fail(_message):
                raise KeyboardInterrupt

            conn._ws.send = fail
            app_request_arg = AppRequest("GET", "/model")
            with pytest.raises(MuseProblem) as caught:
                await conn.send(app_request_arg, Effect.READ)
            assert caught.value.problem.type.endswith("interrupted")

    asyncio.run(run())


@pytest.mark.parametrize("failure", [OSError("gone"), TimeoutError()])
def test_a_failed_send_marks_the_connection_closed(fake_hatch, failure) -> None:
    async def run() -> None:
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:

            async def fail(_message):
                raise failure

            conn._ws.send = fail
            app_request_arg = AppRequest("GET", "/model")
            with pytest.raises(MuseProblem):
                await conn.send(app_request_arg, Effect.READ)
            assert conn.broken

    asyncio.run(run())


def test_read_after_spend_is_unconfirmed(fake_hatch) -> None:
    async def run() -> None:
        flow = Flow()
        async with await HatchConnection.open(
            {}, flow=flow, endpoint=fake_hatch.endpoint
        ) as conn:
            await conn.send(AppRequest("POST", "/chat/stream"), Effect.SPEND)

            async def fail(_message):
                raise OSError("private socket detail")

            conn._ws.send = fail
            app_request_arg = AppRequest("GET", "/model")
            with pytest.raises(MuseProblem) as caught:
                await conn.send(app_request_arg, Effect.READ)
            assert caught.value.problem.type.endswith("submit-unconfirmed")

    asyncio.run(run())


def test_corrupt_ciphertext_is_fatal(fake_hatch) -> None:
    async def run() -> None:
        fake_hatch.corrupt_next = True
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            handle = await conn.send(AppRequest("GET", "/model"), Effect.READ)
            with pytest.raises(MuseProblem) as caught:
                await handle.next_event(1)
            assert caught.value.problem.type.endswith("protocol-changed")

    asyncio.run(run())


def test_oversize_websocket_message_closes_as_protocol_changed(fake_hatch) -> None:
    async def run() -> None:
        fake_hatch.oversize_next = True
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            handle = await conn.send(AppRequest("GET", "/model"), Effect.READ)
            with pytest.raises(MuseProblem) as caught:
                await handle.next_event(1)
            assert caught.value.problem.type.endswith("protocol-changed")

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["corrupt_next", "oversize_next"])
def test_one_shot_fault_is_not_consumed_by_an_older_connection(
    fake_hatch, fault: str
) -> None:
    def ping() -> AppRequest:
        return AppRequest("GET", "/model")

    async def run() -> None:
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as older:
            fake_hatch.reset()
            setattr(fake_hatch, fault, True)
            before_new = await older.send(ping(), Effect.READ)
            first_event: object = None
            with contextlib.suppress(MuseProblem):
                first_event = await before_new.next_event(1)
            assert getattr(fake_hatch, fault)
            assert isinstance(first_event, AppResponse)
            async with await HatchConnection.open(
                {}, flow=Flow(), endpoint=fake_hatch.endpoint
            ) as newer:
                after_new = await older.send(ping(), Effect.READ)
                second_event: object = None
                with contextlib.suppress(MuseProblem):
                    second_event = await after_new.next_event(1)
                assert getattr(fake_hatch, fault)
                assert isinstance(second_event, AppResponse)
                newer_handle = await newer.send(ping(), Effect.READ)
                with pytest.raises(MuseProblem) as caught:
                    await newer_handle.next_event(1)
                assert caught.value.problem.type.endswith("protocol-changed")

    asyncio.run(run())


def test_a_late_request_from_an_earlier_connection_is_not_recorded(fake_hatch) -> None:
    async def run() -> None:
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as earlier:
            fake_hatch.reset()
            handle = await earlier.send(AppRequest("GET", "/model"), Effect.READ)
            assert isinstance(await handle.next_event(1), AppResponse)
            assert fake_hatch.received == []

    asyncio.run(run())


def test_queue_overflow_closes_connection(fake_hatch) -> None:
    async def run() -> None:
        fake_hatch.delay_s = 0.02
        fake_hatch.routes[("GET", "/many")] = lambda _: [b"x", b"y", b"z"]
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            handle = await conn.send(AppRequest("GET", "/many"), Effect.READ)
            cast(Any, conn._streams[handle.stream_id].queue)._maxsize = 1
            # A bound on a hang, not on speed: a busy runner can take over 200 ms.
            await asyncio.wait_for(conn._receiver, 5)
            with pytest.raises(MuseProblem) as caught:
                await handle.next_event(0.01)
            assert caught.value.problem.type.endswith("protocol-changed")

    asyncio.run(run())


def test_reset_ends_the_stream_with_a_mapped_problem(fake_hatch) -> None:
    async def run() -> None:
        fake_hatch.reset_on = "/reset"
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            handle = await conn.send(AppRequest("GET", "/reset"), Effect.READ)
            with pytest.raises(MuseProblem) as caught:
                await handle.next_event(1)
            assert caught.value.problem.type.endswith("network")

    asyncio.run(run())


def test_stream_event_timeout_is_mapped(fake_hatch) -> None:
    async def run() -> None:
        fake_hatch.delay_s = 0.1
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            handle = await conn.send(AppRequest("GET", "/model"), Effect.READ)
            with pytest.raises(MuseProblem) as caught:
                await handle.next_event(0.01)
            assert caught.value.problem.type.endswith("network")

    asyncio.run(run())


def test_closed_connection_rejects_new_stream(fake_hatch) -> None:
    async def run() -> None:
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            await conn.close()
            app_request_arg = AppRequest("GET", "/model")
            with pytest.raises(MuseProblem):
                await conn.send(app_request_arg, Effect.READ)

    asyncio.run(run())


def test_close_failure_uses_mapped_problem(fake_hatch) -> None:
    async def run() -> None:
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            original = conn._ws.close

            async def fail():
                raise OSError("private socket detail")

            conn._ws.close = fail
            with pytest.raises(MuseProblem) as caught:
                await conn.close()
            assert caught.value.problem.type.endswith("network")
            conn._ws.close = original
            await conn.close()

    asyncio.run(run())


async def _failing_close() -> None:
    raise OSError("private socket detail")


async def _open_with_failing_close(fake_hatch):
    """Open a connection whose close raises; return it and its real close."""
    conn = await HatchConnection.open({}, flow=Flow(), endpoint=fake_hatch.endpoint)
    real_close = conn._ws.close
    conn._ws.close = _failing_close
    return conn, real_close


def test_failed_close_still_stops_the_receiver(fake_hatch) -> None:
    async def run() -> None:
        conn, real_close = await _open_with_failing_close(fake_hatch)
        with pytest.raises(MuseProblem):
            await conn.close()
        assert conn._receiver.done()
        await real_close()

    asyncio.run(run())


def test_failed_close_does_not_fail_a_successful_block(fake_hatch) -> None:
    async def run() -> None:
        conn, real_close = await _open_with_failing_close(fake_hatch)
        async with conn:
            pass
        assert conn._receiver.done()
        await real_close()

    asyncio.run(run())


def test_failed_close_does_not_replace_the_blocks_exception(fake_hatch) -> None:
    async def run() -> None:
        conn, real_close = await _open_with_failing_close(fake_hatch)
        try:
            async with conn:
                raise KeyError("real outcome")
        finally:
            await real_close()

    run_arg = run()
    with pytest.raises(KeyError):
        asyncio.run(run_arg)


def test_unknown_stream_frames_are_dropped(fake_hatch) -> None:
    async def run() -> None:
        fake_hatch.unsolicited(99)
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            handle = await conn.send(AppRequest("GET", "/model"), Effect.READ)
            event = await handle.next_event(1)
            assert isinstance(event, AppResponse)
            assert conn._unknown_frames == 1

    asyncio.run(run())


def test_stream_ids_start_at_one_and_increase(fake_hatch) -> None:
    async def run() -> None:
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            one = await conn.send(AppRequest("GET", "/one"), Effect.READ)
            two = await conn.send(AppRequest("GET", "/two"), Effect.READ)
            assert (one.stream_id, two.stream_id) == (1, 2)
            await one.next_event(0.2)
            await two.next_event(0.2)

    asyncio.run(run())


def test_concurrent_streams_are_demultiplexed_in_reverse_order(fake_hatch) -> None:
    async def run() -> None:
        fake_hatch.reverse_responses = True
        fake_hatch.routes[("GET", "/first")] = lambda _: (200, b"first")
        fake_hatch.routes[("GET", "/second")] = lambda _: (200, b"second")
        async with await HatchConnection.open(
            {}, flow=Flow(), endpoint=fake_hatch.endpoint
        ) as conn:
            first = await conn.send(AppRequest("GET", "/first"), Effect.READ)
            second = await conn.send(AppRequest("GET", "/second"), Effect.READ)
            first_event, second_event = (
                await first.next_event(0.2),
                await second.next_event(0.2),
            )
            assert isinstance(first_event, AppResponse)
            assert first_event.body == b"first"
            assert isinstance(second_event, AppResponse)
            assert second_event.body == b"second"

    asyncio.run(run())


def _service(verb: str, path: str) -> int:
    service, _ = decode_request_envelope(
        encode_request_envelope(1, AppRequest(verb, path))
    )
    return service


def test_the_sentinel_is_reachable_for_the_list_of_approvals() -> None:
    assert _service("GET", "/approvals") == 1


@pytest.mark.parametrize(
    ("verb", "path"),
    [
        *((r.verb, r.path) for name, r in ROUTES.items() if name != "approvals"),
        ("POST", "/approvals"),
        ("POST", "/approvals/x/decide"),
        ("GET", "/approvals/x"),
        ("GET", "/approvals/"),
        ("GET", "/approvals?x=1"),
        ("get", "/approvals"),
    ],
)
def test_no_other_request_reaches_another_service(verb: str, path: str) -> None:
    assert _service(verb, path) == 0
