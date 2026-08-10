"""Tests for the transport that closes the DNS rebinding window.

Nothing here reaches the network. Plain HTTP runs against a server on ``127.0.0.1``;
the TLS handshakes run entirely in memory, over ``ssl.MemoryBIO`` pairs, with no socket
involved at all. The in-memory route is not a shortcut: it is a real handshake between a
real client context and a real server certificate, and it keeps the result independent
of whatever sits in the machine's network path — TLS-inspecting antivirus, for one,
re-signs even loopback connections and would make a certificate test measure the proxy
instead of the transport.

The hostnames in the URLs — ``nao-existe.invalid``, ``pinned.test`` — live in TLDs
reserved by RFC 2606/6761 so they never resolve. That is what makes a successful request
proof that the connection followed the pinned address rather than a name lookup;
``test_control_hostname_does_not_resolve`` is the control for that claim and the only
test that performs a lookup.
"""

from __future__ import annotations

import http.server
import socket
import ssl
import threading
import typing
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from enxame.adapters.pinned_transport import PinnedTransport

# Self-signed certificate for `pinned.test`, generated offline with a 100 year validity.
# It exists only so the TLS tests have something real to verify against; the private key
# is public by construction and must never be used anywhere else. The certificate
# carries a single SAN, `DNS:pinned.test`, and deliberately no IP SAN: a transport that
# verified the certificate against the pinned address instead of against the hostname
# could not complete a handshake with it, so the omission is what gives the TLS tests
# their teeth.
CERT_PEM = """-----BEGIN CERTIFICATE-----
MIIBmjCCAUGgAwIBAgIUFRu6ytPPXxVFFItKzDmzfdsFi34wCgYIKoZIzj0EAwIw
FjEUMBIGA1UEAwwLcGlubmVkLnRlc3QwIBcNMjYwODEwMTE1NTIxWhgPMjEyNjA3
MTcxMTU1MjFaMBYxFDASBgNVBAMMC3Bpbm5lZC50ZXN0MFkwEwYHKoZIzj0CAQYI
KoZIzj0DAQcDQgAEFkonM/xI/35rIwc+Y1TOE2l9DiVCBXK/q5EJPMcPQABSAupj
r83Yfm3ggeqkgK1vIVYcc0othcEoE4uCaBeTx6NrMGkwHQYDVR0OBBYEFKU0InRV
/9/2yGo8yZn+wEzTfixRMB8GA1UdIwQYMBaAFKU0InRV/9/2yGo8yZn+wEzTfixR
MBYGA1UdEQQPMA2CC3Bpbm5lZC50ZXN0MA8GA1UdEwEB/wQFMAMBAf8wCgYIKoZI
zj0EAwIDRwAwRAIgMdmMJnA2whKw68w1CIRvoCvNu9ejX7gjcG+kXqJKFucCIG0F
7aGhKv23WHwI5+2WCCEXE6IpbqyIg8zZrqiHgqWH
-----END CERTIFICATE-----
"""

KEY_PEM = """-----BEGIN PRIVATE KEY-----
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgMomtJljXQp+KZXQb
owe5O3aY46yEzQBMLAPHLIOZ6NehRANCAAQWSicz/Ej/fmsjBz5jVM4TaX0OJUIF
cr+rkQk8xw9AAFIC6mOvzdh+beCB6qSArW8hVhxzSi2FwSgTi4JoF5PH
-----END PRIVATE KEY-----
"""

UNRESOLVABLE_HOST = "nao-existe.invalid"
CERTIFICATE_HOST = "pinned.test"
OTHER_HOST = "other-name.test"
# TEST-NET-3 (RFC 5737): a documentation address, so a test that somehow escaped the
# fake network backend would fail rather than reach anything.
PINNED_TLS_IP = "203.0.113.9"


# --- A loopback server that records what each request carried ---------------------


class RecordingServer:
    """A plain HTTP server on ``127.0.0.1`` that keeps every request it receives.

    The recorded ``Host`` header is how the tests read back which hostname the client
    actually put on the wire.
    """

    def __init__(self) -> None:
        self.requests: list[dict[str, typing.Any]] = []
        records = self.requests

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _record_and_reply(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                records.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers.items()),
                        "body": self.rfile.read(length) if length else b"",
                    }
                )
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = b"pinned-ok"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = _record_and_reply
            do_POST = _record_and_reply

            def log_message(self, *args: typing.Any) -> None:
                """Keep the server's access log out of the pytest output."""

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.port: int = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


@pytest.fixture
def server() -> Iterator[RecordingServer]:
    running = RecordingServer()
    yield running
    running.close()


# --- A network backend that performs the TLS handshake in memory ------------------


class HandshakeObserved(Exception):
    """Ends the request once the handshake has been observed.

    Only the handshake is under test, so there is no reason to implement encrypted
    application data on top of the in-memory streams.
    """


class MemoryTLSStream:
    """Stands in for a connected socket and completes a real TLS handshake over BIOs."""

    def __init__(self, record: dict[str, typing.Any], cert: Path, key: Path) -> None:
        self._record = record
        self._cert = cert
        self._key = key

    async def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> MemoryTLSStream:
        # `server_hostname` is what httpcore derived from the request; recording it
        # shows which name reached the TLS layer.
        self._record["server_hostname"] = server_hostname

        server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_context.load_cert_chain(certfile=str(self._cert), keyfile=str(self._key))
        sni_names: list[str | None] = []
        server_context.sni_callback = lambda obj, name, ctx: sni_names.append(name)
        self._record["sni_names"] = sni_names

        client_in, client_out = ssl.MemoryBIO(), ssl.MemoryBIO()
        server_in, server_out = ssl.MemoryBIO(), ssl.MemoryBIO()
        # `ssl_context` is the client context httpcore built from the transport's
        # settings, untouched: whatever verification it is configured for applies here.
        client = ssl_context.wrap_bio(client_in, client_out, server_hostname=server_hostname)
        server = server_context.wrap_bio(server_in, server_out, server_side=True)

        client_done = server_done = False
        for _ in range(50):
            for side, done in ((client, client_done), (server, server_done)):
                if done:
                    continue
                try:
                    side.do_handshake()
                except ssl.SSLWantReadError:
                    continue
                if side is client:
                    client_done = True
                else:
                    server_done = True
            server_in.write(client_out.read())
            client_in.write(server_out.read())
            if client_done and server_done:
                break
        else:  # pragma: no cover - only reachable if the handshake stops converging
            raise RuntimeError("the in-memory TLS handshake did not complete")

        self._record["peercert"] = client.getpeercert()
        raise HandshakeObserved

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return b""  # pragma: no cover - the handshake ends the request

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        return None  # pragma: no cover - the handshake ends the request

    async def aclose(self) -> None:
        return None

    def get_extra_info(self, info: str) -> typing.Any:
        return None


class MemoryTLSBackend:
    """A network backend that never opens a socket and records where it was asked to."""

    def __init__(self, cert: Path, key: Path) -> None:
        self.record: dict[str, typing.Any] = {}
        self._cert = cert
        self._key = key

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: typing.Any = None,
    ) -> MemoryTLSStream:
        self.record["connected_to"] = (host, port)
        return MemoryTLSStream(self.record, self._cert, self._key)

    async def sleep(self, seconds: float) -> None:
        return None  # pragma: no cover - only used by httpcore's retry path


@pytest.fixture
def tls_files(tmp_path: Path) -> tuple[Path, Path]:
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cert.write_text(CERT_PEM)
    key.write_text(KEY_PEM)
    return cert, key


def install_memory_backend(
    transport: PinnedTransport, tls_files: tuple[Path, Path]
) -> MemoryTLSBackend:
    """Replace the connection pool's network backend with the in-memory one.

    ``httpx`` does not expose the backend, so this reaches into ``httpcore``'s pool. If
    that attribute is ever renamed the assertion fails loudly, which is the point: a
    silent miss would let a test connect for real and still look green.
    """
    pool = transport._pool
    assert hasattr(pool, "_network_backend"), "httpcore no longer exposes _network_backend"
    backend = MemoryTLSBackend(*tls_files)
    pool._network_backend = backend
    return backend


def trusting_client_context() -> ssl.SSLContext:
    """A client context that trusts the test certificate and nothing else.

    ``create_default_context`` leaves ``check_hostname`` and ``verify_mode`` at their
    secure defaults; only the trust anchor changes. No test here turns verification off.
    """
    return ssl.create_default_context(cadata=CERT_PEM)


# --- Property 1: the connection goes to the pinned address ------------------------


def test_control_hostname_does_not_resolve() -> None:
    """Control for the pinning tests: the hostname they use has no address.

    Without this, a passing pinning test would be ambiguous — the request could have
    succeeded because the name happened to resolve to loopback. This is the only test
    that performs a lookup, and it skips rather than fails when a resolver hijacks
    NXDOMAIN, since that says something about the network, not about the transport.
    """
    try:
        resolved = socket.getaddrinfo(UNRESOLVABLE_HOST, 80)
    except socket.gaierror:
        return
    pytest.skip(f"resolver hijacks reserved TLDs: {UNRESOLVABLE_HOST} -> {resolved}")


async def test_reaches_server_pinned_at_ip_though_hostname_is_unresolvable(
    server: RecordingServer,
) -> None:
    """The request arrives even though its hostname has no address at all.

    A transport that resolved the URL hostname would fail here with a DNS error, so the
    response is the proof that the connection followed the pinned address.
    """
    url = f"http://{UNRESOLVABLE_HOST}:{server.port}/hello"
    async with httpx.AsyncClient(transport=PinnedTransport("127.0.0.1"), timeout=5.0) as client:
        response = await client.get(url)

    assert response.status_code == 200
    assert response.text == "pinned-ok"
    assert [record["path"] for record in server.requests] == ["/hello"]


async def test_without_pinning_the_same_request_never_arrives(
    server: RecordingServer,
) -> None:
    """The same request on a plain transport cannot reach the server.

    The negative half of the pinning proof: the previous test is not passing for some
    reason unrelated to the transport.
    """
    url = f"http://{UNRESOLVABLE_HOST}:{server.port}/hello"
    async with httpx.AsyncClient(timeout=5.0) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(url)

    assert server.requests == []


async def test_tcp_connection_targets_the_pinned_address(
    tls_files: tuple[Path, Path],
) -> None:
    """The address handed to the socket layer is the pinned one, port intact.

    Read at the point where the connection is actually opened, so it holds regardless
    of what the URL says.
    """
    transport = PinnedTransport(PINNED_TLS_IP, verify=trusting_client_context())
    backend = install_memory_backend(transport, tls_files)

    async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
        with pytest.raises(HandshakeObserved):
            await client.get(f"https://{CERTIFICATE_HOST}:8443/x")

    assert backend.record["connected_to"] == (PINNED_TLS_IP, 8443)


async def test_ipv6_address_reaches_the_socket_layer_unbracketed(
    tls_files: tuple[Path, Path],
) -> None:
    """An IPv6 pin survives the trip through the URL.

    The address has to be bracketed to sit in a URL and unbracketed to be connected to,
    and a transport that got that wrong would fail only for IPv6 hosts.
    """
    transport = PinnedTransport("2001:db8::1", verify=trusting_client_context())
    backend = install_memory_backend(transport, tls_files)

    async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
        with pytest.raises(HandshakeObserved):
            await client.get(f"https://{CERTIFICATE_HOST}/x")

    assert backend.record["connected_to"] == ("2001:db8::1", 443)
    assert backend.record["sni_names"] == [CERTIFICATE_HOST]


# --- Property 4: the Host header keeps the original hostname ----------------------


async def test_host_header_carries_the_hostname_not_the_pinned_ip(
    server: RecordingServer,
) -> None:
    url = f"http://{UNRESOLVABLE_HOST}:{server.port}/vhost"
    async with httpx.AsyncClient(transport=PinnedTransport("127.0.0.1"), timeout=5.0) as client:
        await client.get(url)

    host_header = server.requests[0]["headers"]["Host"]
    assert host_header == f"{UNRESOLVABLE_HOST}:{server.port}"
    assert "127.0.0.1" not in host_header


# --- Property 2: the handshake presents the original hostname as SNI --------------


async def test_handshake_sends_the_hostname_as_sni(tls_files: tuple[Path, Path]) -> None:
    """The server reads the original hostname out of the ClientHello.

    The name comes from the server side of a real handshake, so this observes what the
    client sent rather than what it intended to send — while the connection itself went
    to the pinned address.
    """
    transport = PinnedTransport(PINNED_TLS_IP, verify=trusting_client_context())
    backend = install_memory_backend(transport, tls_files)

    async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
        with pytest.raises(HandshakeObserved):
            await client.get(f"https://{CERTIFICATE_HOST}/x")

    assert backend.record["connected_to"] == (PINNED_TLS_IP, 443)
    assert backend.record["server_hostname"] == CERTIFICATE_HOST
    assert backend.record["sni_names"] == [CERTIFICATE_HOST]


# --- Property 3: the certificate is verified against the original hostname --------


async def test_certificate_is_verified_against_the_hostname(
    tls_files: tuple[Path, Path],
) -> None:
    """A handshake pinned to an address completes against a certificate for the name.

    The certificate has a single SAN, ``DNS:pinned.test``, and no IP SAN, and the client
    context keeps ``check_hostname`` on, so the handshake could only succeed by matching
    the certificate against the hostname. Verifying against ``203.0.113.9`` would have
    failed here.
    """
    context = trusting_client_context()
    assert context.check_hostname is True
    assert context.verify_mode is ssl.CERT_REQUIRED

    transport = PinnedTransport(PINNED_TLS_IP, verify=context)
    backend = install_memory_backend(transport, tls_files)

    async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
        with pytest.raises(HandshakeObserved):
            await client.get(f"https://{CERTIFICATE_HOST}/x")

    assert backend.record["peercert"]["subjectAltName"] == (("DNS", CERTIFICATE_HOST),)


async def test_certificate_for_another_hostname_is_rejected(
    tls_files: tuple[Path, Path],
) -> None:
    """Pinning does not make the hostname check lenient.

    The certificate is trusted but was issued to ``pinned.test`` while the URL names
    ``other-name.test``. A transport that verified against the pinned address, or that
    skipped the hostname check, would let this through.
    """
    transport = PinnedTransport(PINNED_TLS_IP, verify=trusting_client_context())
    backend = install_memory_backend(transport, tls_files)

    async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
        with pytest.raises(ssl.SSLCertVerificationError, match="Hostname mismatch"):
            await client.get(f"https://{OTHER_HOST}/x")

    assert backend.record["server_hostname"] == OTHER_HOST


async def test_untrusted_certificate_is_rejected(tls_files: tuple[Path, Path]) -> None:
    """With the default trust store the self-signed certificate is refused.

    Verification is not merely configured — it decides the outcome.
    """
    transport = PinnedTransport(PINNED_TLS_IP)
    install_memory_backend(transport, tls_files)

    async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
        with pytest.raises(ssl.SSLCertVerificationError, match="self-signed certificate"):
            await client.get(f"https://{CERTIFICATE_HOST}/x")


async def test_request_handed_to_the_parent_transport_keeps_the_hostname(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rewrite reaches the parent transport in the expected shape.

    Corroborates from the other end what the handshake tests observe on the wire: the
    URL host is the pinned address, ``sni_hostname`` holds the original hostname — the
    value ``httpcore`` passes as ``server_hostname`` — and the incoming request is left
    untouched for the caller.
    """
    captured: list[httpx.Request] = []

    async def fake_parent(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fake_parent)

    original = httpx.Request("GET", "https://example.com/path?q=1")
    await PinnedTransport("203.0.113.5").handle_async_request(original)

    pinned = captured[0]
    assert pinned.url.host == "203.0.113.5"
    assert pinned.url.path == "/path"
    assert pinned.url.query == b"q=1"
    assert pinned.extensions["sni_hostname"] == "example.com"
    assert pinned.headers["host"] == "example.com"
    assert original.url.host == "example.com"
    assert "sni_hostname" not in original.extensions


# --- Behaviour the consumer relies on ---------------------------------------------


async def test_plain_http_post_carries_its_body(server: RecordingServer) -> None:
    """Plain HTTP works, which local development needs when TOOL_ALLOW_PRIVATE_IPS."""
    url = f"http://{UNRESOLVABLE_HOST}:{server.port}/submit"
    async with httpx.AsyncClient(transport=PinnedTransport("127.0.0.1"), timeout=5.0) as client:
        response = await client.post(url, json={"ping": "pong"})

    assert response.status_code == 200
    assert server.requests[0]["body"] == b'{"ping":"pong"}'
    assert server.requests[0]["headers"]["Content-Type"] == "application/json"


async def test_redirects_are_not_followed_when_the_client_says_so(
    server: RecordingServer,
) -> None:
    url = f"http://{UNRESOLVABLE_HOST}:{server.port}/redirect"
    async with httpx.AsyncClient(
        transport=PinnedTransport("127.0.0.1"), follow_redirects=False, timeout=5.0
    ) as client:
        response = await client.get(url)

    assert response.status_code == 302
    assert response.headers["Location"] == "/elsewhere"
    assert [record["path"] for record in server.requests] == ["/redirect"]


def test_pinned_address_must_be_an_ip_literal() -> None:
    """A hostname here would put back the resolution this class removes."""
    with pytest.raises(ValueError, match="must be an IP literal"):
        PinnedTransport("example.com")


async def test_pinned_address_with_nothing_listening_fails_fast() -> None:
    """A refused connection surfaces as ConnectError rather than hanging."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()

    url = f"http://{UNRESOLVABLE_HOST}:{closed_port}/"
    async with httpx.AsyncClient(transport=PinnedTransport("127.0.0.1"), timeout=5.0) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(url)


async def test_url_without_a_host_is_refused() -> None:
    transport = PinnedTransport("127.0.0.1")
    with pytest.raises(ValueError, match="no host to pin"):
        await transport.handle_async_request(httpx.Request("GET", "/relative"))
