from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from .frames import SERVER, Frame, ProtocolError, Reader, Status
from .messages import (
    FIRST_PORT,
    KIND_KEEPALIVE,
    KIND_READ,
    KIND_SET,
    LAST_PORT,
    MAX_LEVEL,
    Climate,
    PortReport,
    parse_climate,
    parse_report,
    plan_command,
    read_body,
    settings_body,
    settings_reply_body,
    setup_requests,
)

READ_SIZE = 65536


class SessionError(Exception):
    pass


class ReplyTimeout(SessionError):
    pass


class SilenceTimeout(SessionError):
    pass


class ConnectionLost(SessionError):
    pass


class CommandError(SessionError):
    pass


@dataclass(frozen=True)
class Timing:
    reply_timeout: float = 3.0
    setup_gap: float = 0.1
    keepalive_interval: float = 15.0
    silence_limit: float = 45.0
    read_delay: float = 1.0
    on_gap: float = 2.0
    off_gap: float = 1.0


DEFAULT_TIMING = Timing()


class Session:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        ports: Iterable[int],
        timing: Timing = DEFAULT_TIMING,
        clock: Callable[[], datetime] = datetime.now,
        on_report: Callable[[int, PortReport], None] | None = None,
        on_ready: Callable[[], None] | None = None,
        on_climate: Callable[[], None] | None = None,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._ports = tuple(sorted(set(ports)))
        for port in self._ports:
            if not FIRST_PORT <= port <= LAST_PORT:
                raise ValueError(f"port {port} is not one of the controller's ports")
        self._timing = timing
        self._clock = clock
        self._on_report = on_report
        self._on_ready = on_ready
        self._on_climate = on_climate
        self._counter = 0
        self._waiting: dict[int, asyncio.Future[Frame]] = {}
        self._request_lock = asyncio.Lock()
        self._command_lock = asyncio.Lock()
        self._closed = False
        self._group: asyncio.TaskGroup | None = None
        self._confirming: dict[int, asyncio.Task[None]] = {}
        self.reports: dict[int, PortReport] = {}
        self.climate: Climate | None = None
        self.ready = asyncio.Event()
        self.error: BaseException | None = None

    async def run(self) -> None:
        try:
            async with asyncio.TaskGroup() as group:
                self._group = group
                group.create_task(self._read_loop())
                group.create_task(self._drive())
        except* (SessionError, ProtocolError, OSError) as errors:
            self.error = errors.exceptions[0]
        finally:
            self._shutdown()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._writer.close()

    async def set_port(self, port: int, level: int) -> None:
        if port not in self._ports:
            raise ValueError(f"port {port} is not managed")
        if not 0 <= level <= MAX_LEVEL:
            raise ValueError(f"level {level} is not from 0 to {MAX_LEVEL}")
        if self._closed or not self.ready.is_set():
            raise ConnectionLost("no controller connection is ready")
        async with self._command_lock:
            report = self.reports.get(port) or await self._read_port(port)
            steps = plan_command(report, level, self._timing.on_gap, self._timing.off_gap)
            for index, step in enumerate(steps):
                body = settings_body(step.flag, step.speed, step.mode, port)
                reply = await self._request(SERVER, KIND_SET, body)
                if reply.body != settings_reply_body(port):
                    raise CommandError(
                        "the controller's reply to a setting was not the expected one"
                    )
                if index < len(steps) - 1:
                    await asyncio.sleep(step.pause)
            if steps:
                self._accept(port, PortReport(mode=steps[-1].mode, speed=steps[-1].speed))
                self._confirm_later(port)

    async def _read_loop(self) -> None:
        decoder = Reader()
        while True:
            try:
                data = await asyncio.wait_for(
                    self._reader.read(READ_SIZE), self._timing.silence_limit
                )
            except TimeoutError as error:
                raise SilenceTimeout("nothing arrived from the controller") from error
            if not data:
                raise ConnectionLost("the controller closed the connection")
            for message in decoder.feed(data):
                if isinstance(message, Frame):
                    self._deliver(message)
                elif isinstance(message, Status):
                    self._take_status(message)

    def _deliver(self, frame: Frame) -> None:
        future = self._waiting.pop(frame.counter, None)
        if future is not None and not future.done():
            future.set_result(frame)

    def _take_status(self, status: Status) -> None:
        self.climate = parse_climate(status.data)
        if self._on_climate is not None:
            self._on_climate()

    async def _drive(self) -> None:
        for request in setup_requests(self._clock()):
            await self._request(request.frame_type, request.kind, request.body)
            await asyncio.sleep(self._timing.setup_gap)
        await self._read_ports()
        self.ready.set()
        if self._on_ready is not None:
            self._on_ready()
        while True:
            await asyncio.sleep(self._timing.keepalive_interval)
            await self._request(SERVER, KIND_KEEPALIVE)
            await self._read_ports()

    async def _read_ports(self) -> None:
        for port in self._ports:
            await self._read_port(port)

    async def _read_port(self, port: int) -> PortReport:
        reply = await self._request(SERVER, KIND_READ, read_body(port))
        report = parse_report(reply.body)
        self._accept(port, report)
        return report

    def _accept(self, port: int, report: PortReport) -> None:
        self.reports[port] = report
        if self._on_report is not None:
            self._on_report(port, report)

    def _confirm_later(self, port: int) -> None:
        pending = self._confirming.pop(port, None)
        if pending is not None:
            pending.cancel()
        if self._group is not None and not self._closed:
            self._confirming[port] = self._group.create_task(self._confirm(port))

    async def _confirm(self, port: int) -> None:
        await asyncio.sleep(self._timing.read_delay)
        await self._read_port(port)

    async def _request(self, frame_type: int, kind: int, body: bytes = b"") -> Frame:
        async with self._request_lock:
            if self._closed:
                raise ConnectionLost("the connection is closed")
            counter = self._counter
            self._counter = (self._counter + 1) & 0xFFFF
            future: asyncio.Future[Frame] = asyncio.get_running_loop().create_future()
            self._waiting[counter] = future
            self._writer.write(Frame(frame_type, counter, kind, body).encode())
            await self._writer.drain()
            try:
                return await asyncio.wait_for(future, self._timing.reply_timeout)
            except TimeoutError as error:
                self._waiting.pop(counter, None)
                self.close()
                raise ReplyTimeout(f"no reply to frame {counter} of kind {kind:#06x}") from error

    def _shutdown(self) -> None:
        self.close()
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(ConnectionLost("the connection closed before the reply came"))
        self._waiting.clear()
