"""Plant communication resources: RS-485 serial buses and the host's IPv4 addresses.

Devices pick them when they are added: an RTU device on a serial line must use a defined
bus (its line settings come from the bus, so every slave on the line agrees); a TCP or
RTU-over-TCP device listens on 0.0.0.0 or on one specific host address.
Running with `network_mode: host`, the container sees the host's interfaces and aliases.
"""

from __future__ import annotations

import fcntl
import glob
import os
import re
import socket
import stat
import struct
from typing import Literal

from pydantic import BaseModel, Field

STANDARD_BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
ANY_HOST = "0.0.0.0"
# Host /dev bind-mounted read-only (docker-compose: /dev:/hostdev) so adapters plugged in
# after the container started show up live; plain /dev covers bare-metal and `devices:`.
HOST_DEV = os.environ.get("GRIDBENCH_HOSTDEV", "/hostdev")
_SERIAL_NAMES = ("serial/by-id/*", "ttyUSB*", "ttyACM*", "ttyAMA*", "ttyS*", "ttyV*")
SERIAL_GLOBS = tuple(f"{root}/{n}" for root in (HOST_DEV, "/dev") for n in _SERIAL_NAMES)


class SerialBusConfig(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=60)
    device: str = Field(min_length=5, max_length=120)
    baudrate: int = 19200
    parity: Literal["N", "E", "O"] = "E"
    stopbits: int = Field(default=1, ge=1, le=2)
    bytesize: Literal[7, 8] = 8


def is_serial_device(path: str) -> bool:
    """True when the path exists and is a character device (tty, USB adapter, pty)."""
    try:
        return stat.S_ISCHR(os.stat(path).st_mode)
    except OSError:
        return False


def is_usable_serial(path: str) -> bool:
    """Character device the process may open read/write (permissions + cgroup rule).
    The cgroup only shows on open(), so try it non-blocking without touching the line."""
    if not is_serial_device(path) or not os.access(path, os.R_OK | os.W_OK):
        return False
    try:
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError:
        return False
    os.close(fd)
    return True


def detected_serial_ports() -> list[str]:
    found: list[str] = []
    for pattern in SERIAL_GLOBS:
        paths = sorted(glob.glob(pattern), key=lambda p: [int(x) if x.isdigit() else x
                                                         for x in re.split(r"(\d+)", p)])
        found += [p for p in paths if is_serial_device(p)]
    # ttyS0…31 always exist on PCs; keep only the first 4 of each root to avoid noise
    legacy = [p for root in (HOST_DEV, "/dev")
              for p in [q for q in found if q.startswith(f"{root}/ttyS")][4:]]
    found = [p for p in dict.fromkeys(found) if p not in legacy]
    # same adapter seen twice (by-id link + ttyUSBn): keep the stable by-id name
    by_id = {os.path.realpath(p) for p in found if "/serial/by-id/" in p}
    found = [p for p in found if "/serial/by-id/" in p or os.path.realpath(p) not in by_id]
    return [p for p in found if is_usable_serial(p)]


def _hex_ip(h: str) -> str:
    return socket.inet_ntoa(struct.pack("<I", int(h, 16)))


def _primary_by_iface() -> dict[str, str]:
    """ip → interface for each interface's primary address (SIOCGIFADDR)."""
    out: dict[str, str] = {}
    try:
        names = os.listdir("/sys/class/net")
    except OSError:
        return out
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for name in names:
            try:
                res = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name[:15].encode()))
                out[socket.inet_ntoa(res[20:24])] = name
            except OSError:
                continue
    return out


def local_ipv4() -> list[dict]:
    """IPv4 addresses of the host (aliases included) with their interface, from /proc."""
    routes: list[tuple[int, int, str]] = []
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                iface, dest, _gw, _fl, _rc, _use, _met, mask, *_ = line.split()
                routes.append((int(dest, 16), int(mask, 16), iface))
    except OSError:
        pass
    ips: list[str] = []
    try:
        with open("/proc/net/fib_trie") as f:
            lines = f.read().splitlines()
        for i, line in enumerate(lines):
            if "/32 host LOCAL" in line and i > 0:
                ip = lines[i - 1].split()[-1]
                if ip not in ips:
                    ips.append(ip)
    except OSError:
        ips = [socket.gethostbyname(socket.gethostname())]
    primary = _primary_by_iface()
    out = []
    for ip in ips:
        raw = struct.unpack("<I", socket.inet_aton(ip))[0]
        best = max((r for r in routes if raw & r[1] == r[0] and r[1]), key=lambda r: bin(r[1]).count("1"),
                   default=None)
        iface = "lo" if ip.startswith("127.") else (best[2] if best else primary.get(ip, "?"))
        prefix = bin(best[1]).count("1") if best else 32
        out.append({"ip": ip, "iface": iface, "prefix": prefix})
    return out


def host_ips() -> set[str]:
    return {a["ip"] for a in local_ipv4()}


def hosts_overlap(a: str, b: str) -> bool:
    return a == b or ANY_HOST in (a, b)
