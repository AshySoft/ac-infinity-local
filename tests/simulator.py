from __future__ import annotations

import asyncio
from dataclasses import dataclass

from custom_components.ac_infinity_local.frames import (
    CONTROLLER,
    STATUS_LENGTH,
    STATUS_PREFIX,
    Frame,
    Reader,
)
from custom_components.ac_infinity_local.messages import (
    KIND_CLOCK,
    KIND_KEEPALIVE,
    KIND_READ,
    KIND_SET,
    MODE_OFF,
    MODE_ON,
    TAG_FLAG,
    TAG_MODE,
    TAG_PORT,
    TAG_SPEED,
    parse_entries,
    settings_reply_body,
)


def status_message(temperature: int = 2249, humidity: int = 4289) -> bytes:
    body = bytearray(STATUS_LENGTH)
    body[: len(STATUS_PREFIX)] = STATUS_PREFIX
    body[8:10] = temperature.to_bytes(2, "big", signed=True)
    body[10:12] = humidity.to_bytes(2, "big", signed=True)
    return bytes(body)


@dataclass
class PortState:
    mode: int
    flag: int
    speed: int


@dataclass(frozen=True)
class Setting:
    port: int
    flag: int
    speed: int
    mode: int


class Controller:
    def __init__(self) -> None:
        self.ports = {
            0: PortState(MODE_ON, 1, 1),
            1: PortState(MODE_OFF, 0, 0),
            2: PortState(MODE_ON, 0, 10),
            3: PortState(MODE_OFF, 0, 6),
            4: PortState(MODE_OFF, 0, 6),
        }
        self.received: list[Frame] = []
        self.settings: list[Setting] = []
        self.silent_kinds: set[int] = set()
        self.silent_after_setup = False
        self.send_status = True
        self.status = status_message()
        self.wrong_ack = False
        self.apply_settings = True
        self.damage_next_reply = False
        self.closed = asyncio.Event()
        self._writer: asyncio.StreamWriter | None = None
        self._task: asyncio.Task[None] | None = None

    async def connect(self, host: str, port: int, source: str | None = None) -> None:
        reader, writer = await asyncio.open_connection(
            host, port, local_addr=(source, 0) if source else None
        )
        self._writer = writer
        self._task = asyncio.create_task(self._serve(reader, writer))

    async def disconnect(self) -> None:
        if self._writer is not None:
            self._writer.close()
        if self._task is not None:
            await self._task

    def send(self, data: bytes) -> None:
        assert self._writer is not None
        self._writer.write(data)

    def kinds(self) -> list[int]:
        return [frame.kind for frame in self.received]

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        decoder = Reader()
        try:
            while data := await reader.read(65536):
                for message in decoder.feed(data):
                    if isinstance(message, Frame):
                        self._answer(message, writer)
        except OSError:
            pass
        finally:
            writer.close()
            self.closed.set()

    def _answer(self, frame: Frame, writer: asyncio.StreamWriter) -> None:
        self.received.append(frame)
        if frame.kind in self.silent_kinds:
            return
        if self.silent_after_setup and frame.kind == KIND_KEEPALIVE:
            return
        body = self._body(frame)
        reply = Frame(CONTROLLER, frame.counter, frame.kind, body).encode()
        if self.damage_next_reply:
            self.damage_next_reply = False
            reply = reply[:-1] + bytes([reply[-1] ^ 0x01])
        writer.write(reply)
        if frame.kind == KIND_KEEPALIVE and self.send_status:
            writer.write(self.status)

    def _body(self, frame: Frame) -> bytes:
        if frame.kind == KIND_READ:
            return self._read(frame.body)
        if frame.kind == KIND_SET:
            return self._set(frame.body)
        if frame.kind == KIND_CLOCK:
            return bytes(4)
        return b""

    def _read(self, body: bytes) -> bytes:
        if len(body) == 3 and body[:2] == bytes([0x00, TAG_PORT]):
            port = body[2]
            state = self.ports.get(port, PortState(MODE_OFF, 0, 0))
            entries = bytes([0x00, 18]) + bytes(18)
            entries += bytes([TAG_MODE, 1, state.mode, TAG_FLAG, 1, state.flag])
            entries += bytes([TAG_SPEED, 1, state.speed, 0x13, 2, 0, 0])
            return entries + bytes([TAG_PORT, port])
        return bytes([body[0], 0, TAG_PORT, body[-1]])

    def _set(self, body: bytes) -> bytes:
        entries = parse_entries(body)
        port = body[-1]
        state = self.ports[port]
        flag, speed, mode = entries[TAG_FLAG][0], entries[TAG_SPEED][0], entries[TAG_MODE][0]
        if self.apply_settings:
            state.flag, state.speed, state.mode = flag, speed, mode
        self.settings.append(Setting(port, flag, speed, mode))
        if self.wrong_ack:
            return settings_reply_body(port)[:-1] + bytes([port ^ 0x01])
        return settings_reply_body(port)
