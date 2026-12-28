"""core/netguard.py (docs/decisions/0051): the addresses and ports a company's own mail server may have, and the
connection to the address checked with the certificate checked against the name."""

import socket
import ssl
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from powererp.core import mail, netguard

PUBLIC = ["93.184.215.14", "8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8", "2002:808:808::1", "64:ff9b::808:808"]
REFUSED = [
    "127.0.0.1",
    "127.8.9.1",
    "0.0.0.0",
    "10.1.2.3",
    "172.16.0.1",
    "172.31.255.255",
    "192.168.0.1",
    "169.254.169.254",
    "100.64.0.1",
    "192.0.2.1",
    "198.18.0.1",
    "224.0.0.1",
    "240.0.0.1",
    "255.255.255.255",
    "::",
    "::1",
    "::127.0.0.1",
    "fe80::1",
    "fe80::1%eth0",
    "fc00::1",
    "fd12:3456::1",
    "fec0::1",
    "ff02::1",
    "2001:db8::1",
    "2001::1",
    "::ffff:127.0.0.1",
    "::ffff:7f00:1",
    "::ffff:169.254.169.254",
    "2002:7f00:1::1",
    "2002:a00:1::1",
    "64:ff9b::7f00:1",
    "64:ff9b::a00:1",
    "64:ff9b:1::1",
    "",
    "localhost",
]


@pytest.mark.parametrize("address", PUBLIC)
def test_public(address):
    assert netguard.is_public(address)


@pytest.mark.parametrize("address", REFUSED)
def test_refused(address):
    assert not netguard.is_public(address)


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "localhost", "2130706433", "0x7f.1", "127.1", "[::1]", "::1", "", "a..b"]
)
def test_the_ways_to_write_this_server(host):
    """The real resolver: a number, a short or hexadecimal form is the loopback address, or no address at all."""
    with pytest.raises(netguard.ServerRefused) as e:
        netguard.checked_addresses(host, 587)
    assert e.value.field == "host"


def test_the_ports():
    for port in (0, 22, 24, 80, 443, 1025, 5432, 6379, 65535):
        with pytest.raises(netguard.ServerRefused) as e:
            netguard.checked_addresses("8.8.8.8", port)
        assert e.value.field == "port"
    assert [netguard.checked_addresses("8.8.8.8", p) for p in netguard.PORTS] == [["8.8.8.8"]] * 4


def test_only_the_environment_lifts_the_rule(monkeypatch):
    for value, allowed in (("", False), ("0", False), ("true", False), ("1", True)):
        monkeypatch.setenv("ERP_MAIL_ALLOW_PRIVATE", value)
        assert netguard.private_allowed() is allowed
    monkeypatch.delenv("ERP_MAIL_ALLOW_PRIVATE")
    assert netguard.private_allowed() is False


class Reached(Exception):
    pass


def test_tls_checks_the_host_name_not_the_address(monkeypatch):
    opened, names = [], []
    monkeypatch.setattr(netguard.socket, "create_connection", lambda address, timeout: opened.append(address) or "sock")

    class Context(ssl.SSLContext):
        def wrap_socket(self, sock, server_hostname=None, **kw):
            names.append((sock, server_hostname))
            raise Reached

    with pytest.raises(Reached):
        netguard.PinnedSMTPSSL(
            "smtp.client.example", 465, addresses=["8.8.8.8"], timeout=1, context=Context(ssl.PROTOCOL_TLS_CLIENT)
        )
    assert opened == [("8.8.8.8", 465)] and names == [("sock", "smtp.client.example")]


def test_at_most_two_addresses_are_tried(monkeypatch):
    opened = []

    def dead(address, timeout):
        opened.append(address[0])
        raise OSError("dead")

    monkeypatch.setattr(netguard.socket, "create_connection", dead)
    with pytest.raises(OSError):
        netguard.PinnedSMTP("smtp.client.example", 25, addresses=["8.8.8.8", "8.8.4.4", "1.1.1.1"], timeout=1)
    assert opened == ["8.8.8.8", "8.8.4.4"]


def slow_server(first, wrap=None):
    """A mail server that sends one more line of the same answer every 0.2 s, for ever. Returns its port."""
    listening = socket.create_server(("127.0.0.1", 0))

    def serve():
        conn, _ = listening.accept()
        try:
            if wrap is not None:
                conn = wrap(conn)
            conn.sendall(first)
            while True:
                conn.sendall(b"250-wait\r\n")
                time.sleep(0.2)
        except OSError:
            pass
        finally:
            conn.close()
            listening.close()

    threading.Thread(target=serve, daemon=True).start()
    return listening.getsockname()[1]


def test_a_server_that_answers_slowly_for_ever_is_cut(monkeypatch):
    monkeypatch.setattr(netguard, "checked_addresses", lambda host, port: ["127.0.0.1"])
    monkeypatch.setattr(mail, "COMPANY_DEADLINE", 1)
    transport = mail.SmtpTransport("smtp.client.example", slow_server(b""), "starttls", guarded=True)
    start = time.monotonic()
    with pytest.raises(mail.MailFailed) as e:
        transport.send(mail.EmailMessage())
    assert e.value.code == "smtp_error"
    assert time.monotonic() - start < 6


def certificate(folder):
    x509 = pytest.importorskip("cryptography.x509")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "smtp.client.example")])
    now = datetime.now(UTC)
    made = x509.CertificateBuilder(name, name, key.public_key(), 1, now - timedelta(days=1), now + timedelta(days=1))
    pem = made.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    (folder / "server.pem").write_bytes(private + pem)
    return str(folder / "server.pem")


def test_the_deadline_works_inside_tls(tmp_path):
    pem = certificate(tmp_path)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(pem)
    port = slow_server(b"220 ready\r\n", lambda conn: server.wrap_socket(conn, server_side=True))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # the name is checked in the test above; here, the time
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    start = time.monotonic()
    with netguard.PinnedSMTPSSL(
        "smtp.client.example", port, addresses=["127.0.0.1"], timeout=5, deadline=1, context=context
    ) as smtp:
        with pytest.raises((OSError, netguard.smtplib.SMTPException)):
            smtp.ehlo()
    assert time.monotonic() - start < 5


def test_a_closed_connection_leaves_no_timer(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as listening:
        threading.Thread(target=lambda: listening.accept()[0].sendall(b"554 no\r\n"), daemon=True).start()
        before = threading.active_count()
        smtp = netguard.PinnedSMTP("", 0, addresses=["127.0.0.1"], timeout=2, deadline=60)  # no host: not connected yet
        with pytest.raises(OSError):
            smtp.connect("127.0.0.1", 1)
        smtp.connect("127.0.0.1", listening.getsockname()[1])
        assert smtp._cut is not None
        smtp.close()
        time.sleep(0.3)
        assert smtp._cut is None and threading.active_count() <= before
