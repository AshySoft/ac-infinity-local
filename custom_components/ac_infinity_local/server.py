from __future__ import annotations

import asyncio
import socket
from collections.abc import Callable, Iterable
from datetime import datetime

from .messages import PortReport
from .session import DEFAULT_TIMING, Session, Timing


class Server:
    def __init__(
        self,
        host: str,
        port: int,
        ports: Iterable[int],
        timing: Timing = DEFAULT_TIMING,
        clock: Callable[[], datetime] = datetime.now,
        on_report: Callable[[int, PortReport], None] | None = None,
        on_connected: Callable[[Session], None] | None = None,
        on_disconnected: Callable[[], None] | None = None,
        on_climate: Callable[[], None] | None = None,
        controller: str | None = None,
        on_refused: Callable[[str], None] | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._ports = tuple(ports)
        self._timing = timing
        self._clock = clock
        self._on_report = on_report
        self._on_connected = on_connected
        self._on_disconnected = on_disconnected
        self._on_climate = on_climate
        self._on_refused = on_refused
        self.controller = controller
        self._server: asyncio.Server | None = None
        self.session: Session | None = None

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("the server is not listening")
        return self._server.sockets[0].getsockname()[1]

    async def start(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.setsockopt(socket.IPPROTO_IP, socket.IP_FREEBIND, 1)
            listener.bind((self._host, self._port))
            self._server = await asyncio.start_server(self._handle, sock=listener)
        except BaseException:
            listener.close()
            raise

    async def stop(self) -> None:
        if self._server is None:
            return
        self._server.close()
        if self.session is not None:
            self.session.close()
        await self._server.wait_closed()
        self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        address = writer.get_extra_info("peername")[0]
        if self.controller not in (None, address):
            writer.close()
            if self._on_refused is not None:
                self._on_refused(address)
            return
        session = Session(
            reader,
            writer,
            self._ports,
            self._timing,
            self._clock,
            self._on_report,
            on_ready=lambda: self._ready(session, address),
            on_climate=self._on_climate,
        )
        previous, self.session = self.session, session
        if previous is not None:
            previous.close()
        await session.run()
        if self.session is session:
            self.session = None
            if session.ready.is_set() and self._on_disconnected is not None:
                self._on_disconnected()

    def _ready(self, session: Session, address: str) -> None:
        if self.session is not session:
            return
        self.controller = address
        if self._on_connected is not None:
            self._on_connected(session)
