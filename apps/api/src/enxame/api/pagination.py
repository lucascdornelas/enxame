"""The cursor a paginated list hands back, and reads on the way in.

A cursor is a **position**, not a page number, and the difference is the reason to have one:
an offset re-counts from the start of a table that is growing underneath the reader, so a
run created between two requests shifts every later page by one and the reader sees a row
twice or not at all. A position is a row that exists; what comes after it is the same set
however many rows arrive above it.

The position is the pair ``(created_at, id)`` (§4.1), and both halves are load-bearing.
``created_at`` alone is not a total order — a tick fires every due trigger in one pass, so
several runs share a microsecond — and a cursor that could not tell them apart would either
skip the rest of that instant or replay it for ever.

**Opaque on purpose.** It is base64 of a private encoding, not a readable pair, so nothing
outside this service learns to assemble one. A client that did would be depending on the
query's ordering key, and the day that changes every such client breaks in a way this side
cannot detect.
"""

from __future__ import annotations

import base64
import binascii
import uuid
from datetime import UTC, datetime

# Not a printable separator anyone would type, and not one that appears in either half: an
# ISO timestamp has colons and dashes, a UUID has dashes.
_SEPARATOR = "|"


def encode_cursor(created_at: datetime, run_id: uuid.UUID) -> str:
    """The position of this row, as the string a client passes back.

    ``urlsafe`` because it travels as a query parameter, and unpadded because a trailing
    ``=`` is percent-encoded by some clients and not by others — which would make the same
    cursor arrive as two different strings.
    """
    raw = f"{created_at.isoformat()}{_SEPARATOR}{run_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID] | None:
    """The position a cursor names, or ``None`` for anything this service did not issue.

    ``None`` rather than a fallback to the first page. A client following ``next_cursor``
    that was quietly handed the beginning again would loop for ever over the same rows and
    never reach the end — a failure that looks like working software. The route answers 400
    instead, which is the truth: the value came from somewhere else.
    """
    try:
        # The padding stripped above is restored here: base64 decodes in blocks of four, and
        # ``binascii`` refuses a length that is not a multiple of it.
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None

    stamp, separator, identifier = raw.partition(_SEPARATOR)
    if not separator:
        return None

    try:
        created_at = datetime.fromisoformat(stamp)
        run_id = uuid.UUID(identifier)
    except ValueError:
        return None

    # Compared against a ``TIMESTAMPTZ``. A naive value reaching that comparison is either
    # an error from the driver or a silent reinterpretation in the server's local zone —
    # and the second shifts the page boundary by the offset with nothing looking wrong.
    # Every cursor this module issues is aware, so this only catches a hand-built one.
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    return created_at, run_id
