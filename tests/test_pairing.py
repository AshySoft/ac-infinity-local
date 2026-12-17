from __future__ import annotations

import asyncio
import io

import pytest

from pairing.blufi import (
    CONTROL,
    DATA,
    SUBTYPE_ACK,
    SUBTYPE_REPORT,
    PairingError,
    Reply,
    frame,
    pair,
    pairing_frames,
    parse_reply,
    wifi_report,
)

NAME = "Tent-Controller"
PASSWORD = "0123456789abcdef0123456789abcdef"
SERVER = "192.168.1.5:6665"
MODE_FRAME = bytes.fromhex("0808000101")
NAME_FRAME = bytes.fromhex("0900010f54656e742d436f6e74726f6c6c6572")
CONNECT_FRAME = bytes.fromhex("0c000300")
SERVER_FRAME = bytes.fromhex("4d0004103139322e3136382e312e353a36363635")
ACK = bytes.fromhex("0004000100")
ACCESS_POINT = bytes.fromhex("020000000001")
REPORT_BODY = bytes([1, 0, 0, 1, 6]) + ACCESS_POINT + bytes([2, len(NAME)]) + NAME.encode()
REPORT = bytes([0x3D, 0x04, 1, len(REPORT_BODY)]) + REPORT_BODY
NOT_CONNECTED = bytes.fromhex("3d040103010100")
ERROR = bytes.fromhex("490401010b")
SERVER_TEXT = bytes([0x4D, 0x04, 2, 8]) + b"set TCP\x00"
SERVER_ECHO = bytes([0x4D, 0x04, 3, len(SERVER)]) + SERVER.encode()
QUICK = {"reply_timeout": 0.2, "gap": 0.0}


class ScriptedController:
    def __init__(self, answers: dict[bytes, list[bytes]]) -> None:
        self.answers = answers
        self.written: list[bytes] = []
        self.replies: asyncio.Queue[bytes] = asyncio.Queue()

    async def write(self, data: bytes) -> None:
        self.written.append(data)
        for answer in self.answers.get(data[:1], []):
            self.replies.put_nowait(answer)


def test_the_five_frames_are_the_ones_the_controller_accepted() -> None:
    mode, name, password, connect, server = pairing_frames(NAME, PASSWORD, SERVER)
    assert mode == MODE_FRAME
    assert name == NAME_FRAME
    assert password == bytes([0x0D, 0x00, 2, 32]) + PASSWORD.encode()
    assert connect == CONNECT_FRAME
    assert server == SERVER_FRAME


def test_a_frame_is_type_control_sequence_and_length_then_the_data() -> None:
    assert frame(DATA, 19, 4, b"ab") == bytes.fromhex("4d0004026162")
    assert frame(CONTROL, 2, 0, b"\x01", ack=True) == MODE_FRAME
    with pytest.raises(ValueError):
        frame(DATA, 19, 0, bytes(256))


@pytest.mark.parametrize(
    ("name", "password", "server"),
    [
        ("", PASSWORD, SERVER),
        ("n" * 33, PASSWORD, SERVER),
        (NAME, "short", SERVER),
        (NAME, "p" * 64, SERVER),
        (NAME, PASSWORD, "192.168.1.5"),
        (NAME, PASSWORD, ":6665"),
        (NAME, PASSWORD, "192.168.1.5:port"),
        (NAME, PASSWORD, "192.168.1.5:70000"),
    ],
)
def test_values_the_controller_cannot_take_are_refused(
    name: str, password: str, server: str
) -> None:
    with pytest.raises(ValueError):
        pairing_frames(name, password, server)


def test_a_reply_is_split_into_its_fields() -> None:
    assert parse_reply(ACK) == Reply(CONTROL, SUBTYPE_ACK, 0, b"\x00")
    assert parse_reply(REPORT).is_a(DATA, SUBTYPE_REPORT)
    for broken in (b"", ACK[:3], ACK + b"\x00", REPORT[:-1]):
        with pytest.raises(PairingError):
            parse_reply(broken)


def test_a_wifi_report_gives_the_state_the_access_point_and_the_name() -> None:
    report = wifi_report(parse_reply(REPORT))
    assert report.connected
    assert report.state_text == "connected with an address"
    assert report.access_point == ACCESS_POINT
    assert report.name == NAME
    refused = wifi_report(parse_reply(NOT_CONNECTED))
    assert not refused.connected
    assert refused.state_text == "not connected"
    assert refused.access_point is None
    with pytest.raises(PairingError):
        wifi_report(parse_reply(ACK))


async def test_pairing_sends_the_frames_in_order_and_returns_the_report() -> None:
    controller = ScriptedController(
        {
            MODE_FRAME[:1]: [ACK],
            CONNECT_FRAME[:1]: [REPORT],
            SERVER_FRAME[:1]: [SERVER_TEXT, SERVER_ECHO],
        }
    )
    report = await pair(controller.write, controller.replies, NAME, PASSWORD, SERVER, **QUICK)
    assert report.name == NAME
    assert controller.written == pairing_frames(NAME, PASSWORD, SERVER)


async def test_the_name_waits_for_the_acknowledgement() -> None:
    controller = ScriptedController({})
    with pytest.raises(PairingError, match="did not answer"):
        await pair(controller.write, controller.replies, NAME, PASSWORD, SERVER, **QUICK)
    assert controller.written == [MODE_FRAME]


async def test_the_server_is_not_sent_to_a_controller_that_did_not_connect() -> None:
    controller = ScriptedController({MODE_FRAME[:1]: [ACK], CONNECT_FRAME[:1]: [NOT_CONNECTED]})
    with pytest.raises(PairingError, match="not connected"):
        await pair(controller.write, controller.replies, NAME, PASSWORD, SERVER, **QUICK)
    assert controller.written[-1] == CONNECT_FRAME


async def test_an_error_from_the_controller_fails_the_pairing() -> None:
    controller = ScriptedController({MODE_FRAME[:1]: [ACK], CONNECT_FRAME[:1]: [ERROR]})
    with pytest.raises(PairingError, match="error 11"):
        await pair(controller.write, controller.replies, NAME, PASSWORD, SERVER, **QUICK)


async def test_pairing_fails_when_the_server_is_not_repeated() -> None:
    controller = ScriptedController(
        {MODE_FRAME[:1]: [ACK], CONNECT_FRAME[:1]: [REPORT], SERVER_FRAME[:1]: [SERVER_TEXT]}
    )
    with pytest.raises(PairingError, match="did not answer"):
        await pair(controller.write, controller.replies, NAME, PASSWORD, SERVER, **QUICK)


def run_program(monkeypatch: pytest.MonkeyPatch, password: str, *arguments: str) -> int:
    from pairing import __main__ as program

    class NothingFound:
        @staticmethod
        async def find_device_by_address(address: str, **options: float) -> None:
            return None

    monkeypatch.setattr(program, "BleakScanner", NothingFound)
    monkeypatch.setattr("sys.argv", ["pairing", *arguments])
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    return program.main()


def test_the_program_refuses_a_bad_value_before_it_looks_for_the_controller(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    status = run_program(
        monkeypatch, "short", "--address", "02:00:00:00:00:02", "--name", NAME, "--server", SERVER
    )
    assert status == 2
    assert "8 to 63" in capsys.readouterr().out


def test_the_program_says_how_to_start_pairing_when_the_controller_is_not_found(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    status = run_program(
        monkeypatch, PASSWORD, "--address", "02:00:00:00:00:02", "--name", NAME, "--server", SERVER
    )
    assert status == 2
    assert "Port button" in capsys.readouterr().out
