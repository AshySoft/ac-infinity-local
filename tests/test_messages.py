from __future__ import annotations

from datetime import datetime

import pytest

from custom_components.ac_infinity_local.frames import FIRST_REQUEST, SERVER, ProtocolError
from custom_components.ac_infinity_local.messages import (
    KIND_CLOCK,
    KIND_KEEPALIVE,
    KIND_READ,
    MODE_OFF,
    MODE_ON,
    Climate,
    PortReport,
    Step,
    clock_body,
    parse_climate,
    parse_entries,
    parse_report,
    plan_command,
    read_body,
    settings_body,
    settings_reply_body,
    setup_requests,
)

REPORT = (
    bytes([0x00, 18])
    + bytes(18)
    + bytes([0x10, 1, MODE_ON, 0x11, 1, 0, 0x12, 1, 7, 0x13, 3, 1, 2, 3, 0xFF, 1])
)


def test_a_report_gives_its_mode_and_speed() -> None:
    assert parse_report(REPORT) == PortReport(mode=MODE_ON, speed=7)


def test_the_level_of_a_port_is_its_speed_only_while_the_mode_is_on() -> None:
    assert PortReport(MODE_ON, 7).level == 7
    assert PortReport(MODE_OFF, 7).level == 0
    assert PortReport(3, 7).level == 0


def test_a_report_without_a_speed_is_refused() -> None:
    with pytest.raises(ProtocolError):
        parse_report(bytes([0x10, 1, MODE_ON, 0xFF, 1]))


def test_entries_stop_at_the_port_entry() -> None:
    assert parse_entries(bytes([0x10, 1, 2, 0xFF, 1, 0x12, 1, 5])) == {0x10: b"\x02"}


def test_an_entry_cut_off_is_refused() -> None:
    with pytest.raises(ProtocolError):
        parse_entries(bytes([0x10, 3, 2]))
    with pytest.raises(ProtocolError):
        parse_entries(bytes([0x10]))


def test_the_clock_body_matches_the_captured_one() -> None:
    assert clock_body(datetime(2026, 12, 16, 4, 25, 52)).hex() == "1a0c1004193400000025"


def test_a_settings_body_names_the_three_tags_and_the_port() -> None:
    assert settings_body(1, 0, 1, 1).hex() == "110101120100100101ff01"
    assert settings_reply_body(2).hex() == "110012001000ff02"


def test_the_setup_is_the_nine_requests_in_order() -> None:
    now = datetime(2026, 12, 16, 4, 25, 52)
    requests = [
        (request.frame_type, request.kind, request.body.hex()) for request in setup_requests(now)
    ]
    assert requests == [
        (FIRST_REQUEST, KIND_READ, "00ff00"),
        (SERVER, KIND_READ, "00ff04"),
        (SERVER, KIND_READ, "00ff03"),
        (SERVER, KIND_READ, "00ff02"),
        (SERVER, KIND_READ, "00ff01"),
        (SERVER, KIND_READ, "3637ff00"),
        (FIRST_REQUEST, KIND_READ, "01ff00"),
        (SERVER, KIND_CLOCK, "1a0c1004193400000025"),
        (SERVER, KIND_KEEPALIVE, ""),
    ]


def test_a_read_asks_for_the_port_after_the_all_tags_entry() -> None:
    assert read_body(2).hex() == "00ff02"


@pytest.mark.parametrize(
    ("report", "level", "steps"),
    [
        (PortReport(MODE_OFF, 0), 3, [Step(1, 0, 1, 2.0), Step(1, 0, 2, 2.0), Step(1, 3, 2, 0)]),
        (PortReport(MODE_ON, 5), 0, [Step(1, 0, 2, 1.0), Step(1, 0, 1, 1.0), Step(0, 0, 1, 0)]),
        (PortReport(MODE_ON, 5), 8, [Step(1, 8, 2, 0)]),
        (PortReport(MODE_ON, 5), 5, []),
        (PortReport(MODE_OFF, 5), 0, []),
        (PortReport(3, 4), 0, [Step(1, 0, 2, 1.0), Step(1, 0, 1, 1.0), Step(0, 0, 1, 0)]),
        (PortReport(3, 4), 4, [Step(1, 0, 1, 2.0), Step(1, 0, 2, 2.0), Step(1, 4, 2, 0)]),
    ],
)
def test_a_command_plans_the_frames_of_the_design(
    report: PortReport, level: int, steps: list[Step]
) -> None:
    assert plan_command(report, level, on_gap=2.0, off_gap=1.0) == steps


def test_the_readings_of_the_probe_are_read_from_a_status_message_of_the_controller() -> None:
    status = bytes.fromhex(
        "1eff020907304c4108c910c1007c00000602"
        "0000000013ec000100000000ffff000100000000ffff000100000000ffff000100000000"
    )
    assert parse_climate(status) == Climate(temperature=22.49, humidity=42.89)


def test_a_reading_the_controller_does_not_have_is_none() -> None:
    missing = bytes(8) + bytes.fromhex("80008000") + bytes(42)
    assert parse_climate(missing) == Climate(temperature=None, humidity=None)
