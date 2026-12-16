from __future__ import annotations

import asyncio

import pytest

from custom_components.ac_infinity_local.frames import FIRST_REQUEST, SERVER, ProtocolError
from custom_components.ac_infinity_local.messages import (
    KIND_CLOCK,
    KIND_KEEPALIVE,
    KIND_READ,
    KIND_SET,
    MODE_OFF,
    MODE_ON,
    PortReport,
    clock_body,
)
from custom_components.ac_infinity_local.server import Server
from custom_components.ac_infinity_local.session import (
    CommandError,
    ConnectionLost,
    ReplyTimeout,
    SilenceTimeout,
    Timing,
)

from .conftest import FAST, FIXED_TIME, Harness
from .simulator import Controller, Setting


async def wait_until(condition, seconds: float = 3.0) -> None:
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.005)


async def test_the_setup_sends_the_nine_requests_in_order(harness: Harness) -> None:
    controller = Controller()
    await harness.attach(controller)
    setup = controller.received[:9]
    assert [frame.counter for frame in setup] == list(range(9))
    assert [frame.frame_type for frame in setup] == [
        FIRST_REQUEST,
        SERVER,
        SERVER,
        SERVER,
        SERVER,
        SERVER,
        FIRST_REQUEST,
        SERVER,
        SERVER,
    ]
    assert [frame.kind for frame in setup] == [KIND_READ] * 7 + [KIND_CLOCK, KIND_KEEPALIVE]
    assert [frame.body.hex() for frame in setup[:7]] == [
        "00ff00",
        "00ff04",
        "00ff03",
        "00ff02",
        "00ff01",
        "3637ff00",
        "01ff00",
    ]
    assert setup[7].body == clock_body(FIXED_TIME)
    assert setup[8].body == b""
    await controller.disconnect()


async def test_after_the_setup_each_managed_port_is_read(harness: Harness) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    reads = [frame.body.hex() for frame in controller.received[9:11]]
    assert reads == ["00ff01", "00ff02"]
    assert session.reports == {1: PortReport(MODE_OFF, 0), 2: PortReport(MODE_ON, 10)}
    assert harness.reports[:2] == [(1, PortReport(MODE_OFF, 0)), (2, PortReport(MODE_ON, 10))]
    assert len(harness.connected) == 1
    await controller.disconnect()


async def test_the_keepalive_repeats_and_reads_the_ports_each_time(harness: Harness) -> None:
    controller = Controller()
    await harness.attach(controller)
    await wait_until(lambda: controller.kinds().count(KIND_KEEPALIVE) >= 4)
    kinds = controller.kinds()
    after_setup = kinds[9:]
    assert after_setup[:2] == [KIND_READ, KIND_READ]
    keepalive = after_setup.index(KIND_KEEPALIVE)
    assert after_setup[keepalive : keepalive + 3] == [KIND_KEEPALIVE, KIND_READ, KIND_READ]
    await controller.disconnect()


async def test_a_port_set_on_gets_the_three_frames_of_the_design(harness: Harness) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    await session.set_port(1, 3)
    assert controller.settings == [
        Setting(1, 1, 0, MODE_OFF),
        Setting(1, 1, 0, MODE_ON),
        Setting(1, 1, 3, MODE_ON),
    ]
    assert session.reports[1] == PortReport(MODE_ON, 3)
    assert session.reports[1].level == 3
    await controller.disconnect()


async def test_a_port_set_off_gets_the_three_frames_of_the_design(harness: Harness) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    await session.set_port(1, 3)
    controller.settings.clear()
    await session.set_port(1, 0)
    assert controller.settings == [
        Setting(1, 1, 0, MODE_ON),
        Setting(1, 1, 0, MODE_OFF),
        Setting(1, 0, 0, MODE_OFF),
    ]
    assert session.reports[1] == PortReport(MODE_OFF, 0)
    await controller.disconnect()


async def test_a_level_change_on_a_port_that_is_on_gets_one_frame(harness: Harness) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    await session.set_port(1, 3)
    controller.settings.clear()
    await session.set_port(1, 6)
    assert controller.settings == [Setting(1, 1, 6, MODE_ON)]
    assert session.reports[1].level == 6
    await controller.disconnect()


async def test_a_port_already_in_the_state_asked_for_is_sent_nothing(harness: Harness) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    await session.set_port(1, 0)
    await session.set_port(2, 10)
    assert controller.settings == []
    await session.set_port(1, 4)
    controller.settings.clear()
    await session.set_port(1, 4)
    assert controller.settings == []
    await controller.disconnect()


SLOW_CONFIRM = Timing(
    reply_timeout=0.4,
    setup_gap=0.0,
    keepalive_interval=30.0,
    silence_limit=5.0,
    read_delay=0.3,
    on_gap=0.01,
    off_gap=0.01,
)


def port_reads(controller: Controller, port: int) -> int:
    body = bytes([0x00, 0xFF, port])
    return sum(1 for frame in controller.received if frame.kind == KIND_READ and frame.body == body)


async def test_a_command_returns_before_the_confirming_read() -> None:
    harness = Harness(SLOW_CONFIRM)
    await harness.server.start()
    controller = Controller()
    session = await harness.attach(controller)
    reads_before = port_reads(controller, 1)
    started = asyncio.get_running_loop().time()
    await session.set_port(1, 3)
    elapsed = asyncio.get_running_loop().time() - started
    assert elapsed < SLOW_CONFIRM.read_delay
    assert session.reports[1] == PortReport(MODE_ON, 3)
    assert port_reads(controller, 1) == reads_before
    await wait_until(lambda: port_reads(controller, 1) == reads_before + 1)
    assert session.reports[1] == PortReport(MODE_ON, 3)
    await controller.disconnect()
    await harness.server.stop()


async def test_the_confirming_read_corrects_a_state_the_controller_did_not_apply() -> None:
    harness = Harness(SLOW_CONFIRM)
    await harness.server.start()
    controller = Controller()
    session = await harness.attach(controller)
    controller.apply_settings = False
    await session.set_port(1, 3)
    assert session.reports[1] == PortReport(MODE_ON, 3)
    await wait_until(lambda: session.reports[1] == PortReport(MODE_OFF, 0))
    assert (1, PortReport(MODE_OFF, 0)) in harness.reports
    await controller.disconnect()
    await harness.server.stop()


async def test_a_newer_command_replaces_a_read_still_waiting() -> None:
    harness = Harness(SLOW_CONFIRM)
    await harness.server.start()
    controller = Controller()
    session = await harness.attach(controller)
    reads_before = port_reads(controller, 1)
    await session.set_port(1, 3)
    await session.set_port(1, 6)
    await asyncio.sleep(SLOW_CONFIRM.read_delay * 3)
    assert port_reads(controller, 1) == reads_before + 1
    assert session.reports[1] == PortReport(MODE_ON, 6)
    await controller.disconnect()
    await harness.server.stop()


async def test_the_second_port_is_set_by_its_own_number(harness: Harness) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    await session.set_port(2, 0)
    assert {setting.port for setting in controller.settings} == {2}
    assert session.reports[2] == PortReport(MODE_OFF, 0)
    await controller.disconnect()


async def test_a_port_that_is_not_managed_or_a_level_out_of_range_is_refused(
    harness: Harness,
) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    with pytest.raises(ValueError):
        await session.set_port(3, 1)
    with pytest.raises(ValueError):
        await session.set_port(1, 11)
    with pytest.raises(ValueError):
        await session.set_port(1, -1)
    await controller.disconnect()


async def test_a_missing_reply_to_a_setting_fails_the_command_and_closes(
    harness: Harness,
) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    controller.silent_kinds.add(KIND_SET)
    with pytest.raises(ReplyTimeout):
        await session.set_port(1, 3)
    await asyncio.wait_for(harness.disconnected_event.wait(), 3)
    assert harness.server.session is None
    assert harness.disconnected == 1
    await controller.disconnect()


async def test_a_reply_with_another_body_fails_the_command_and_keeps_the_connection(
    harness: Harness,
) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    controller.wrong_ack = True
    with pytest.raises(CommandError):
        await session.set_port(1, 3)
    controller.wrong_ack = False
    await session.set_port(1, 3)
    assert harness.server.session is session
    await controller.disconnect()


async def test_a_missing_reply_during_the_setup_closes_the_connection() -> None:
    harness = Harness()
    await harness.server.start()
    controller = Controller()
    controller.silent_kinds.add(KIND_CLOCK)
    await controller.connect("127.0.0.1", harness.server.port)
    await asyncio.wait_for(controller.closed.wait(), 3)
    assert harness.connected == []
    assert harness.disconnected == 0
    await harness.server.stop()


async def test_a_frame_with_a_wrong_checksum_closes_the_connection(harness: Harness) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    controller.damage_next_reply = True
    await asyncio.wait_for(harness.disconnected_event.wait(), 3)
    assert isinstance(session.error, ProtocolError)
    await controller.disconnect()


async def test_a_connection_with_nothing_arriving_is_closed() -> None:
    timing = Timing(
        reply_timeout=0.4,
        setup_gap=0.0,
        keepalive_interval=30.0,
        silence_limit=0.2,
        read_delay=0.01,
    )
    harness = Harness(timing)
    await harness.server.start()
    controller = Controller()
    session = await harness.attach(controller)
    await asyncio.wait_for(harness.disconnected_event.wait(), 3)
    assert isinstance(session.error, SilenceTimeout)
    await controller.disconnect()
    await harness.server.stop()


async def test_a_new_connection_replaces_the_one_before_it(harness: Harness) -> None:
    first, second = Controller(), Controller()
    first_session = await harness.attach(first)
    second_session = await harness.attach(second)
    await asyncio.wait_for(first.closed.wait(), 3)
    assert harness.server.session is second_session
    assert first_session is not second_session
    assert harness.disconnected == 0
    with pytest.raises(ConnectionLost):
        await first_session.set_port(1, 2)
    await second.disconnect()
    await asyncio.wait_for(harness.disconnected_event.wait(), 3)
    assert harness.disconnected == 1
    assert harness.server.session is None


async def test_the_reports_reach_the_callback_with_their_ports(harness: Harness) -> None:
    controller = Controller()
    session = await harness.attach(controller)
    harness.reports.clear()
    await session.set_port(1, 2)
    assert (1, PortReport(MODE_ON, 2)) in harness.reports
    assert {port for port, _ in harness.reports} <= {1, 2}
    await controller.disconnect()


def test_the_timing_defaults_are_those_of_the_design() -> None:
    timing = Timing()
    assert timing.reply_timeout == 3.0
    assert timing.keepalive_interval == 15.0
    assert timing.silence_limit == 45.0
    assert timing.setup_gap == 0.1
    assert timing.read_delay == 1.0
    assert timing.on_gap == 2.0
    assert timing.off_gap == 1.0
    assert FAST.reply_timeout < timing.reply_timeout


async def test_the_server_listens_on_an_address_no_interface_has_yet() -> None:
    server = Server("192.0.2.77", 0, (1,))
    await server.start()
    assert server.port > 0
    await server.stop()


async def test_a_port_already_in_use_is_still_an_error() -> None:
    first = Server("127.0.0.1", 0, (1,))
    await first.start()
    second = Server("127.0.0.1", first.port, (1,))
    with pytest.raises(OSError):
        await second.start()
    await first.stop()
