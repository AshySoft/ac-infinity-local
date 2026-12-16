from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time

RULES = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "network", "ac-infinity-local.nft"
)
SERVER = ("192.168.89.1", 6665)
CLIENT_TCP = """
import socket, sys
try:
    connection = socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=1.5)
    connection.sendall(b"x")
    print(connection.recv(16).decode())
except OSError as error:
    print("failed", type(error).__name__)
"""
CLIENT_UDP = """
import socket, sys
host = sys.argv[1] + "%client0" if ":" in sys.argv[1] else sys.argv[1]
family = socket.AF_INET6 if ":" in host else socket.AF_INET
sender = socket.socket(family, socket.SOCK_DGRAM)
sender.sendto(b"x", socket.getaddrinfo(host, int(sys.argv[2]), family, socket.SOCK_DGRAM)[0][4])
"""

failures = 0
helpers: list[subprocess.Popen] = []


def check(name: str, condition: bool) -> None:
    global failures
    if not condition:
        failures += 1
    print(("ok   " if condition else "FAIL ") + name, flush=True)


def run(*args: str) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def serve(listener: socket.socket) -> None:
    while True:
        try:
            connection, _ = listener.accept()
        except OSError:
            return
        connection.recv(16)
        connection.sendall(b"server")
        connection.close()


def tcp_server() -> socket.socket:
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(SERVER)
    listener.listen()
    threading.Thread(target=serve, args=(listener,), daemon=True).start()
    return listener


def stop_server(listener: socket.socket) -> None:
    listener.shutdown(socket.SHUT_RDWR)
    listener.close()


def udp_listener(family: int, address: tuple, received: list[int]) -> None:
    listener = socket.socket(family, socket.SOCK_DGRAM)
    listener.bind(address)
    while True:
        listener.recvfrom(16)
        received.append(address[1])


class Sniffer:
    def __init__(self, interface: str) -> None:
        self._socket = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(3))
        self._socket.bind((interface, 0))
        self._socket.setblocking(False)

    def count(self) -> int:
        seen = 0
        while True:
            try:
                frame = self._socket.recv(65535)
            except BlockingIOError:
                return seen
            is_udp = len(frame) >= 42 and frame[12:14] == b"\x08\x00" and frame[23] == 17
            if is_udp and int.from_bytes(frame[36:38], "big") == 9:
                seen += 1


def counter_packets(chain: str) -> int:
    listing = json.loads(run("nft", "-j", "list", "chain", "inet", "ac_infinity_local", chain))
    total = 0
    for item in listing["nftables"]:
        for statement in item.get("rule", {}).get("expr", []):
            if "counter" in statement:
                total += statement["counter"]["packets"]
    return total


def main() -> int:
    run("ip", "link", "set", "lo", "up")
    run("ip", "link", "add", "wlp2s0", "type", "veth", "peer", "name", "client0")
    run("ip", "link", "add", "uplink", "type", "veth", "peer", "name", "world0")
    run("ip", "address", "add", "192.168.89.1/24", "dev", "wlp2s0")
    run("ip", "address", "add", "198.51.100.1/24", "dev", "uplink")
    for name in ("wlp2s0", "uplink", "world0"):
        run("ip", "link", "set", name, "up")
    with open("/proc/sys/net/ipv4/ip_forward", "w") as handle:
        handle.write("1")
    client = subprocess.Popen(["unshare", "--net", "sleep", "120"])
    helpers.append(client)
    time.sleep(0.3)
    run("ip", "link", "set", "client0", "netns", str(client.pid))

    def inside(*args: str) -> str:
        namespace = f"--net=/proc/{client.pid}/ns/net"
        done = subprocess.run(["nsenter", namespace, *args], capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.strip().splitlines()[-1])
        return done.stdout.strip()

    inside("ip", "link", "set", "lo", "up")
    inside("ip", "address", "add", "192.168.89.25/24", "dev", "client0")
    inside("ip", "link", "set", "client0", "up")
    inside("ip", "route", "add", "default", "via", "192.168.89.1")
    for _ in range(100):
        tentative = run("ip", "-6", "address", "show", "tentative")
        tentative += inside("ip", "-6", "address", "show", "tentative")
        if not tentative.strip():
            break
        time.sleep(0.1)

    received: list[int] = []
    listener = tcp_server()
    threading.Thread(
        target=udp_listener, args=(socket.AF_INET, ("192.168.89.1", 67), received), daemon=True
    ).start()
    threading.Thread(
        target=udp_listener, args=(socket.AF_INET, ("192.168.89.1", 53), received), daemon=True
    ).start()
    link_local = next(
        line.split()[1].split("/")[0]
        for line in run(
            "ip", "-6", "address", "show", "dev", "wlp2s0", "scope", "link"
        ).splitlines()
        if "inet6" in line
    )
    threading.Thread(
        target=udp_listener, args=(socket.AF_INET6, ("::", 5353, 0, 0), received), daemon=True
    ).start()
    time.sleep(0.3)
    run(
        "ip",
        "neigh",
        "add",
        "198.51.100.200",
        "lladdr",
        "02:00:00:00:00:01",
        "dev",
        "uplink",
        "nud",
        "permanent",
    )
    world = Sniffer("world0")

    inside("python3", "-I", "-c", CLIENT_UDP, "192.168.89.1", "53")
    inside("python3", "-I", "-c", CLIENT_UDP, link_local, "5353")
    inside("python3", "-I", "-c", CLIENT_UDP, "198.51.100.200", "9")
    time.sleep(0.5)
    check("without the rules UDP port 53 arrives", 53 in received)
    check("without the rules IPv6 arrives", 5353 in received)
    check("without the rules a packet is forwarded to the uplink", world.count() >= 1)
    received.clear()
    run("nft", "-f", RULES)
    run("nft", "-f", RULES)

    for address, port in (("203.0.113.50", "443"), ("198.51.100.200", "80"), ("10.9.8.7", "6665")):
        reply = inside("python3", "-I", "-c", CLIENT_TCP, address, port)
        check(f"a connection to {address} port {port} reaches the server", reply == "server")
    reply = inside("python3", "-I", "-c", CLIENT_TCP, "192.168.89.1", "22")
    check("a connection to thinkpad's own port 22 reaches the server instead", reply == "server")

    inside("python3", "-I", "-c", CLIENT_UDP, "192.168.89.1", "67")
    inside("python3", "-I", "-c", CLIENT_UDP, "192.168.89.1", "53")
    inside("python3", "-I", "-c", CLIENT_UDP, link_local, "5353")
    time.sleep(0.5)
    check("DHCP on UDP port 67 is accepted", 67 in received)
    check("UDP port 53 is dropped", 53 not in received)
    check("IPv6 to thinkpad is dropped", 5353 not in received)
    check("the input chain counted the dropped packets", counter_packets("input") >= 2)

    inside("python3", "-I", "-c", CLIENT_UDP, "198.51.100.200", "9")
    time.sleep(0.5)
    check("a packet routed toward the uplink never leaves", world.count() == 0)
    check("the forward chain counted it", counter_packets("forward") >= 1)

    stop_server(listener)
    for address, port in (("203.0.113.50", "443"), ("192.168.89.1", "6665")):
        reply = inside("python3", "-I", "-c", CLIENT_TCP, address, port)
        check(
            f"with no server a connection to {address} port {port} is left unanswered",
            reply == "failed TimeoutError",
        )
    check("the output chain counted the resets it dropped", counter_packets("output") >= 1)
    listener = tcp_server()
    reply = inside("python3", "-I", "-c", CLIENT_TCP, "203.0.113.50", "443")
    check("a connection reaches the server again once it listens", reply == "server")
    stop_server(listener)

    print(f"{failures} failed", flush=True)
    return 1 if failures else 0


try:
    status = main()
finally:
    for helper in helpers:
        helper.kill()
sys.exit(status)
