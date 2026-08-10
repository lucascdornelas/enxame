from __future__ import annotations

import ipaddress
import typing

import httpx


class PinnedTransport(httpx.AsyncHTTPTransport):
    """Sends a request to an address decided by the caller, never re-resolving the host.

    The network policy (``net_guard.resolve_and_validate``) resolves a hostname and
    returns the address it approved. Handing that address back to ``httpx`` as part of a
    URL is not enough: ``httpx`` would resolve the hostname a second time when opening
    the connection, and a DNS answer that changes between the two resolutions turns an
    approved host into a connection to somewhere else entirely — the cloud metadata
    service, for instance. That is DNS rebinding, and it makes the validation
    decorative. This transport removes the second resolution: the connection goes to the
    address that was validated, because that address is what reaches the socket layer.

    Four things have to hold at once, and three of them are about *not* breaking TLS
    while pinning the connection:

    1. The TCP connection goes to the pinned address. Achieved by rewriting the URL host
       to the address literal, which is what ``httpcore`` turns into the connection
       origin and passes to ``connect_tcp``.
    2. The TLS handshake sends the original hostname as SNI. Rewriting the URL alone
       would send the address, and a server hosting several names behind one address
       would answer with the wrong certificate. The ``sni_hostname`` request extension
       overrides the name used for the handshake.
    3. The certificate is verified against the original hostname. Same mechanism:
       ``httpcore`` passes ``sni_hostname`` as ``server_hostname`` to the TLS layer, and
       ``server_hostname`` is also what the ``ssl`` module matches the certificate
       against. Verification stays on; nothing here disables or relaxes it. Verifying
       against the address instead would fail for every certificate issued to a name,
       and turning verification off would trade SSRF for man-in-the-middle.
    4. The ``Host`` header carries the original hostname, so the server routes the
       request to the right virtual host. The header is copied from the incoming
       request, which the client built from the original URL.

    The incoming request is left untouched; the rewritten copy exists only inside this
    method, so the caller keeps seeing the URL it asked for.

    One caveat about reuse: the connection pool keys connections by origin, and after
    the rewrite the origin is ``(scheme, pinned address, port)`` — the hostname is no
    longer part of the key. Two different hostnames pinned to the same address on one
    transport instance could therefore share a connection whose TLS handshake used the
    other hostname's SNI. Use one transport per validated host, which is also the only
    thing that makes sense: the pinned address was validated for that host alone.
    """

    def __init__(self, pinned_ip: str, **kwargs: typing.Any) -> None:
        """Build a transport that connects to ``pinned_ip``.

        Any other keyword argument is forwarded to :class:`httpx.AsyncHTTPTransport`,
        so TLS settings, limits and retries stay configurable by the caller.

        Raises:
            ValueError: when ``pinned_ip`` is not an IPv4 or IPv6 literal. Accepting a
                hostname here would reintroduce the resolution this class exists to
                avoid, and failing at construction says so far more clearly than a
                connection error later.
        """
        try:
            ipaddress.ip_address(pinned_ip)
        except ValueError as exc:
            raise ValueError(f"pinned address must be an IP literal, got {pinned_ip!r}") from exc

        super().__init__(**kwargs)
        self._pinned_ip = pinned_ip

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Send ``request`` to the pinned address, keeping its hostname everywhere else.

        Raises:
            ValueError: when the request URL has no host, which would leave the TLS
                handshake with no name to verify against.
        """
        raw_host = request.url.raw_host
        if not raw_host:
            raise ValueError(f"request URL has no host to pin: {request.url}")

        # The IDNA-encoded form: `ssl` requires an ASCII `server_hostname`, and it is
        # also the name a server sees in SNI and in the `Host` header.
        hostname = raw_host.decode("ascii")

        headers = httpx.Headers(request.headers)
        # The client normally sets `Host` when it builds the request. Requests created
        # with an explicit stream skip that step, and rewriting the URL afterwards would
        # leave the server without a hostname, so fill the gap before the URL changes.
        headers.setdefault("Host", request.url.netloc.decode("ascii"))

        pinned_request = httpx.Request(
            method=request.method,
            url=request.url.copy_with(host=self._pinned_ip),
            headers=headers,
            stream=request.stream,
            # Always the URL hostname, never whatever the caller may have put here: the
            # name the certificate is checked against has to be the name that was
            # validated, not one supplied alongside it.
            extensions={**request.extensions, "sni_hostname": hostname},
        )
        return await super().handle_async_request(pinned_request)
