from __future__ import annotations

import pytest

from custom_components.ac_infinity_local.frames import (
    CONTROLLER,
    SERVER,
    Frame,
    ProtocolError,
    Reader,
    Status,
    crc16,
)
from custom_components.ac_infinity_local.messages import settings_body, settings_reply_body

COMMAND = bytes.fromhex("a507000b0074050f0003110101120100100101ff0178f2")
PERIODIC = bytes.fromhex("a50700010075d2ef00080625f3")
REPLY = bytes.fromhex("a5170008007458050003110012001000ff012fa7")
STATUS = bytes.fromhex("1eff") + bytes(range(52))


def test_crc16_matches_the_published_check_value() -> None:
    assert crc16(b"123456789") == 0x29B1


def test_encoding_rebuilds_the_captured_frames() -> None:
    assert Frame(SERVER, 0x74, 0x0003, settings_body(1, 0, 1, 1)).encode() == COMMAND
    assert Frame(SERVER, 0x75, 0x0008, b"\x06").encode() == PERIODIC
    assert Frame(CONTROLLER, 0x74, 0x0003, settings_reply_body(1)).encode() == REPLY


def test_reading_gives_back_the_fields_of_each_captured_frame() -> None:
    assert Reader().feed(COMMAND) == [Frame(SERVER, 0x74, 0x0003, settings_body(1, 0, 1, 1))]
    assert Reader().feed(PERIODIC) == [Frame(SERVER, 0x75, 0x0008, b"\x06")]
    assert Reader().feed(REPLY) == [Frame(CONTROLLER, 0x74, 0x0003, settings_reply_body(1))]


def test_a_frame_with_an_empty_body_survives_a_round_trip() -> None:
    frame = Frame(SERVER, 0x0008, 0x0016)
    assert Reader().feed(frame.encode()) == [frame]


def test_a_frame_split_at_every_byte_is_read_once_it_is_whole() -> None:
    reader = Reader()
    messages = []
    for index in range(len(COMMAND)):
        messages += reader.feed(COMMAND[index : index + 1])
    assert messages == [Frame(SERVER, 0x74, 0x0003, settings_body(1, 0, 1, 1))]


def test_several_messages_in_one_chunk_come_out_in_order() -> None:
    messages = Reader().feed(COMMAND + STATUS + REPLY + PERIODIC)
    assert [type(message) for message in messages] == [Frame, Status, Frame, Frame]
    assert messages[1] == Status(STATUS)


def test_a_status_message_split_in_two_is_read_once_it_is_whole() -> None:
    reader = Reader()
    assert reader.feed(STATUS[:20]) == []
    assert reader.feed(STATUS[20:]) == [Status(STATUS)]


@pytest.mark.parametrize("index", range(len(COMMAND)))
def test_changing_any_byte_of_a_frame_is_refused(index: int) -> None:
    damaged = bytearray(COMMAND)
    damaged[index] ^= 0x01
    with pytest.raises(ProtocolError):
        Reader().feed(bytes(damaged))


def test_a_byte_that_starts_nothing_is_refused() -> None:
    with pytest.raises(ProtocolError):
        Reader().feed(b"\x00")


def test_a_status_prefix_with_a_wrong_second_byte_is_refused() -> None:
    with pytest.raises(ProtocolError):
        Reader().feed(b"\x1e\x00")


def test_a_lone_first_byte_of_a_status_message_waits_for_more() -> None:
    reader = Reader()
    assert reader.feed(b"\x1e") == []
    assert reader.feed(STATUS[1:]) == [Status(STATUS)]
