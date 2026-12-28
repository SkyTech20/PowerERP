"""The outside mail servers a company may make the ERP connect to (docs/decisions/0051): public addresses only.

The host and port of a company's own mail server are typed by its administrator, a client of the online service: the
ERP must never open a connection to its own network for it (its database, another container, the metadata service of
the cloud). checked_addresses(host, port) resolves the name once and refuses the server when the port is not a mail
submission port or when ANY of its addresses is not a public one: loopback, private, link-local, carrier-grade NAT,
multicast, reserved, unspecified, also written inside an IPv6 address (IPv4-mapped, 6to4, NAT64, Teredo). The
connection is then made to the address checked (PinnedSMTP / PinnedSMTPSSL), never to the name again: a second DNS
answer cannot point elsewhere. TLS still checks the certificate against the host name.

ERP_MAIL_ALLOW_PRIVATE=1 (the environment of the server: only its owner sets it) lifts both rules, for a server whose
only client is its owner and whose mail server is inside its network. Never set it on the online service.
"""

from __future__ import annotations

import ipaddress
import os
import smtplib
import socket
import threading
import time
from collections.abc import Sequence
from typing import Any

PORTS = (25, 465, 587, 2525)
MAX_TRIED = 2  # addresses tried, one after the other: a name with many dead ones does not hold the request
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_REFUSED_V6 = (
    ipaddress.ip_network("::/96"),  # IPv4-compatible (deprecated), ::, ::1
    ipaddress.ip_network("64:ff9b:1::/48"),  # NAT64 of a local network
    ipaddress.ip_network("2001::/32"),  # Teredo
    ipaddress.ip_network("fec0::/10"),  # site-local (deprecated)
)
Address = ipaddress.IPv4Address | ipaddress.IPv6Address


class ServerRefused(Exception):
    """The server may not be used: field ("host", "port") and reason, for the server's log only."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(reason)
        self.field = field
        self.reason = reason


def private_allowed() -> bool:
    return os.environ.get("ERP_MAIL_ALLOW_PRIVATE", "").strip() == "1"


def is_public(address: str) -> bool:
    """A public unicast address (False for a text that is no address)."""
    try:
        ip: Address = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        inside = ip.ipv4_mapped or ip.sixtofour
        if inside is None and ip in _NAT64:
            inside = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inside is not None:  # what the address reaches is the IPv4 one it carries
            return is_public(str(inside))
        if any(ip in net for net in _REFUSED_V6):
            return False
    return ip.is_global and not (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified
    )


def resolve(host: str, port: int) -> list[str]:
    """The addresses of a name, in the order of the resolver (OSError / UnicodeError when it has none)."""
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in found))


def checked_addresses(host: str, port: int) -> list[str]:
    """The addresses to connect to, all public. ServerRefused otherwise, and for a name with no address."""
    if port not in PORTS:
        raise ServerRefused("port", f"port {port} is not a mail port")
    try:
        addresses = resolve(host, port)
    except (OSError, UnicodeError) as e:
        raise ServerRefused("host", f"{host}: {e}") from None
    if not addresses:
        raise ServerRefused("host", f"{host}: no address")
    refused = [a for a in addresses if not is_public(a)]
    if refused:
        raise ServerRefused("host", f"{host}: {', '.join(refused)} is not a public address")
    return addresses


def _connect(addresses: Sequence[str], port: int, timeout: float) -> socket.socket:
    last: OSError | None = None
    for address in addresses[:MAX_TRIED]:
        try:
            return socket.create_connection((address, port), timeout)
        except OSError as e:
            last = e
    raise last or OSError("no address")


class _Cut:
    """Ends a connection `seconds` from now, unless stopped before: the read or write in progress then fails. It holds
    a duplicate of the socket, so it works the same once TLS has wrapped the first one, whose object it never touches.
    """

    def __init__(self, sock: socket.socket, seconds: float) -> None:
        self._sock = sock.dup()
        self._timer = threading.Timer(seconds, self._end)
        self._timer.daemon = True
        self._timer.start()

    def _end(self) -> None:
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:  # closed already
            pass
        self._sock.close()

    def stop(self) -> None:
        self._timer.cancel()
        self._sock.close()


class PinnedSMTP(smtplib.SMTP):
    """smtplib.SMTP that connects to the addresses given; `host` stays the name TLS checks. deadline: seconds for the
    whole exchange, the connection included (timeout is only that of each step: a server that sends a line now and then
    would hold the request for ever)."""

    _cut: _Cut | None = None

    def __init__(
        self, host: str, port: int, *, addresses: Sequence[str], deadline: float | None = None, **kw: Any
    ) -> None:
        self._addresses = list(addresses)
        self._deadline = deadline
        try:
            super().__init__(host, port, **kw)
        except BaseException:
            self._stop()
            raise

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        start = time.monotonic()
        sock = _connect(self._addresses, port, timeout)
        if self._deadline is not None:
            self._cut = _Cut(sock, max(0.0, self._deadline - (time.monotonic() - start)))
        return sock

    def _stop(self) -> None:
        if self._cut is not None:
            self._cut.stop()
            self._cut = None

    def close(self) -> None:
        self._stop()
        super().close()


class PinnedSMTPSSL(smtplib.SMTP_SSL, PinnedSMTP):
    """The same over TLS from the start: SMTP_SSL wraps the socket PinnedSMTP opened, checked against `host`."""

    def __init__(
        self, host: str, port: int, *, addresses: Sequence[str], deadline: float | None = None, **kw: Any
    ) -> None:
        self._addresses = list(addresses)
        self._deadline = deadline
        try:
            smtplib.SMTP_SSL.__init__(self, host, port, **kw)
        except BaseException:
            self._stop()
            raise


__all__ = [
    "PORTS",
    "PinnedSMTP",
    "PinnedSMTPSSL",
    "ServerRefused",
    "checked_addresses",
    "is_public",
    "private_allowed",
    "resolve",
]
