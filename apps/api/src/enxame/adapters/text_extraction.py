"""Turning an uploaded file into the text that will be chunked and embedded.

One extractor per format the platform accepts, chosen by file extension rather than by the
``Content-Type`` the browser attached. The header is whatever the uploading client decided —
a `.docx` routinely arrives as ``application/octet-stream`` — while the extension is what the
operator named the file, and it is the thing they can correct when the answer is wrong.

**A format with no extractor is refused at registration, not here.** By the time this module
runs, the file has been accepted, stored and queued; a refusal at that point is a document in
``failed`` for a reason the upload form could have said immediately. This module still
refuses — it is the last line, and a row can reach it by a route the form does not own — but
the message is written for whoever reads the document's ``error`` column.

Every extractor is synchronous and CPU-bound. The caller runs them on a worker thread; left
on the event loop, a large PDF blocks every other request in the process.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import PurePosixPath


class UnsupportedDocumentError(Exception):
    """The file's extension names a format this version cannot read."""


def _extract_text(data: bytes) -> str:
    """Plain text and Markdown, which are already the thing.

    Decoded permissively: an operator's notes file is as likely to be Latin-1 from a Windows
    editor as UTF-8, and refusing a document over one malformed byte would lose the other
    ten thousand words. What survives is every character that decoded.
    """
    return data.decode("utf-8", errors="replace")


def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    # Joined on a blank line so the chunker's first separator — the paragraph break — falls
    # on a page boundary. A chunk that spans two pages is legitimate; one that silently
    # runs a heading into the previous page's footer is worse.
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _extract_docx(data: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(data))
    return "\n\n".join(paragraph.text for paragraph in document.paragraphs if paragraph.text)


# Extension to extractor. The keys are what the operator sees in the refusal, so they are
# spelled the way a file is named.
EXTRACTORS: dict[str, Callable[[bytes], str]] = {
    ".txt": _extract_text,
    ".md": _extract_text,
    ".markdown": _extract_text,
    ".pdf": _extract_pdf,
    ".docx": _extract_docx,
}

SUPPORTED_EXTENSIONS = tuple(sorted(EXTRACTORS))


def is_supported(filename: str) -> bool:
    """Whether this platform can read the file — the check the upload form makes."""
    return PurePosixPath(filename).suffix.lower() in EXTRACTORS


def extract_text(filename: str, data: bytes) -> str:
    """The document's text, or a refusal naming the formats that would have worked.

    ``PurePosixPath`` rather than ``os.path``: the name came from an upload and must be read
    the same way on every host. Only the suffix is used — nothing here builds a path out of a
    caller-supplied name, which is the whole reason the stored file has a generated one.
    """
    suffix = PurePosixPath(filename).suffix.lower()
    extractor = EXTRACTORS.get(suffix)
    if extractor is None:
        raise UnsupportedDocumentError(
            f"cannot read {suffix or 'a file with no extension'}: "
            f"supported formats are {', '.join(SUPPORTED_EXTENSIONS)}"
        )
    return extractor(data)
