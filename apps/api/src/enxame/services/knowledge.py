"""Knowledge: an uploaded file becomes searchable chunks, and a question finds them.

The two halves are here together because they are two ends of one decision — the base's
embedding model. Ingestion writes vectors with it; search has to ask its question in the same
vector space, through the same table, or the numbers it ranks by are not comparable. Splitting
them across modules would put a matched pair in two files.

## Ingestion (spec §5.4.1)

``pending`` → ``processing`` → chunks written → ``ready``, or ``failed`` with the reason in
the row. The status is what makes ingestion observable: without it a PDF that failed
extraction is indistinguishable from one still being processed, and the base answers an
empty search with no explanation — which reads as the base being wrong rather than the file.

**The claim is the same mechanism a run uses.** ``tasks.ingestion`` runs with
``task_acks_late``, so a worker killed mid-ingestion gets the task back — and a second
ingestion of the same document would write a second set of chunks. ``claim`` is a conditional
UPDATE off ``pending``, and everything after it runs on the strength of having won it.

**What that leaves, stated rather than discovered.** Every failure this module *observes*
ends in ``failed`` — the ``except`` below is deliberately blind for the same reason
``RunExecutor``'s is. A worker killed outright leaves the document in ``processing``, where
no redelivery will pick it up again, exactly as a killed run used to be stuck in ``running``.
Runs got a sweep in Phase 2; documents have none, and the recovery is to upload the file
again.

## Search (spec §5.4.2)

``KnowledgeSearcher`` answers one question against every base an agent holds. Two numbers
govern it and both are the design's: five hits, and a score floor of 0.3. The floor is the
one that matters — nearest-neighbour search always returns *something*, so without it a
question the base has nothing to say about comes back with its five least-unrelated passages,
which the model then quotes as though they were an answer.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Protocol

import structlog

from enxame.adapters.text_extraction import UnsupportedDocumentError, extract_text
from enxame.domain.models import (
    SOFT_TIME_LIMIT_EXCEEDED,
    Hit,
    KnowledgeBaseRef,
    one_embedding,
)
from enxame.domain.protocols import Embedder

logger = structlog.get_logger(__name__)

# How many passages go to the embedder at once (§5.4.1).
#
# A ceiling on two things at once: what a hosted provider is asked to accept in one request,
# and how much of a large document is held as float vectors at any moment. A 20 MiB file can
# chunk into thousands of passages, and embedding them in one call would be a request some
# providers refuse and a memory spike on every one of them.
EMBED_BATCH = 32

# Chunk size in **characters**, not tokens, and the gap matters enough to state.
#
# §5.4.1 asks for 512 tokens with 64 of overlap. The local model truncates its input at 512
# tokens — and truncation is silent: the tail of an over-long chunk simply never reaches the
# vector, while the full text is still stored and still returned by a search, so the passage
# is retrieved by a meaning computed from its first half. Chunking exactly at the cap leaves
# no room for a tokenizer that disagrees with the estimate.
#
# So the target is set in characters at a pessimistic ratio: multilingual sentencepiece
# tokenizers reach roughly two characters per token on accented Portuguese in the worst case,
# and 1000 characters is therefore ≤ 500 tokens even then. The overlap keeps the spec's
# proportion (~12%), which is what preserves a sentence split across a boundary.
CHUNK_CHARS = 1000
OVERLAP_CHARS = 120

# What ``chunks.token_count`` is filled with, and it is an **estimate** rather than a count.
#
# Nothing bills on it and nothing branches on it; it exists so an operator reading a base can
# see roughly how a document was cut. Counting for real would mean loading the embedding
# model's tokenizer here, which couples chunking to a model the base is free to change.
CHARS_PER_TOKEN = 3


@dataclass(frozen=True, slots=True)
class IngestionTarget:
    """The document to ingest, and the base's decisions about how."""

    document_id: str
    filename: str
    storage_path: str
    embedding_provider: str
    embedding_model: str
    embedding_dim: int


@dataclass(frozen=True, slots=True)
class Chunk:
    """One passage, ready to store."""

    ordinal: int
    content: str
    token_count: int
    embedding: list[float]


class KnowledgeStore(Protocol):
    """Everything ingestion needs written down, declared where it is consumed.

    Same shape as ``run_executor.RunStore``: a port beside its caller, satisfied structurally
    by an implementation that never imports it.
    """

    async def claim(self, document_id: str) -> IngestionTarget | None:
        """Move a pending document to ``processing``, answering it — or ``None``.

        ``None`` means another delivery got there first, or the document is gone. It is an
        ordinary outcome, not a failure.
        """
        ...

    async def store_chunks(self, target: IngestionTarget, chunks: list[Chunk]) -> None:
        """Replace the document's chunks and mark it ready, in one transaction."""
        ...

    async def mark_failed(self, document_id: str, error: str) -> None: ...


class Files(Protocol):
    async def read(self, path: str) -> bytes: ...


class Chunker(Protocol):
    def split(self, text: str) -> list[str]: ...


class RecursiveChunker:
    """``RecursiveCharacterTextSplitter``, adopted rather than written (P1).

    The separators fall through from the largest structure to the smallest — paragraph,
    line, sentence, word — so a cut lands at a boundary a reader would recognise, and only
    a passage with none of them is cut mid-word.

    The import is deferred like every other library import in ``adapters``: this module is
    imported by the API process, which never chunks anything.
    """

    def __init__(self, chunk_chars: int = CHUNK_CHARS, overlap: int = OVERLAP_CHARS) -> None:
        self._chunk_chars = chunk_chars
        self._overlap = overlap
        self._splitter = None

    def split(self, text: str) -> list[str]:
        if self._splitter is None:
            from langchain_text_splitters import RecursiveCharacterTextSplitter

            self._splitter = RecursiveCharacterTextSplitter(
                separators=["\n\n", "\n", ". ", " ", ""],
                chunk_size=self._chunk_chars,
                chunk_overlap=self._overlap,
                length_function=len,
            )
        # Blank chunks are dropped: a document of headings separated by rules produces them,
        # and an embedding of the empty string is a vector that matches everything weakly.
        return [chunk for chunk in self._splitter.split_text(text) if chunk.strip()]


class EmbedderFactory(Protocol):
    """An embedder built from a base's provider and model, on demand.

    A factory rather than an embedder, because the model is the *base's* (D10) and the caller
    does not know which base until the document is claimed. It also keeps a worker that only
    executes runs from ever loading ONNX.
    """

    def __call__(self, provider: str, model: str) -> Embedder: ...


async def ingest_document(
    document_id: str,
    *,
    store: KnowledgeStore,
    files: Files,
    embedder_for: EmbedderFactory,
    chunker: Chunker | None = None,
    soft_time_limit_exceptions: tuple[type[BaseException], ...] = (),
) -> None:
    """Read, extract, chunk, embed and store one document.

    Never raises for a fault in the document. A file this platform cannot read, a PDF with no
    extractable text, a provider that refused the batch — all of them end as ``failed`` with
    the reason in the row, because the operator's next move is to look at the document, and a
    traceback in the worker's log is not where they will look.

    ``soft_time_limit_exceptions`` is injected for the reason ``RunExecutor``'s is: the type
    that means "this outlived the task's time limit" is Celery's, and nothing under
    ``services`` may import a broker. The empty default means an ingestion driven from
    anywhere else simply has no such clause — ``except ()`` matches nothing.
    """
    target = await store.claim(document_id)
    if target is None:
        logger.warning("ingestion.not_claimed", document_id=document_id)
        return

    log = logger.bind(document_id=document_id, filename=target.filename)
    try:
        data = await files.read(target.storage_path)
        # Extraction is synchronous and CPU-bound — a large PDF on the event loop stalls
        # every other coroutine in the worker for its duration.
        text = await asyncio.to_thread(extract_text, target.filename, data)

        pieces = (chunker or RecursiveChunker()).split(text)
        if not pieces:
            # Not an exception: a scanned PDF with no text layer is a real file that this
            # platform cannot search, and the operator needs to be told that specifically —
            # "0 chunks" would read as the ingestion having silently worked.
            await store.mark_failed(
                document_id, "no text could be extracted — the file may be a scan or empty"
            )
            log.warning("ingestion.no_text")
            return

        embedder = embedder_for(target.embedding_provider, target.embedding_model)
        vectors: list[list[float]] = []
        for start in range(0, len(pieces), EMBED_BATCH):
            vectors.extend(await embedder.embed_passages(pieces[start : start + EMBED_BATCH]))

        chunks = [
            Chunk(
                ordinal=ordinal,
                content=piece,
                token_count=max(1, len(piece) // CHARS_PER_TOKEN),
                embedding=vector,
            )
            # ``strict``: one vector per passage is the alignment, and a provider that
            # returned a different number would otherwise store each chunk under the
            # meaning of another — with nothing failing and the base answering nonsense.
            for ordinal, (piece, vector) in enumerate(zip(pieces, vectors, strict=True))
        ]
        await store.store_chunks(target, chunks)
        log.info("ingestion.ready", chunks=len(chunks))

    except soft_time_limit_exceptions:
        # Named before the broad clause, which is the entire reason the clause exists: the
        # exception derives from ``Exception``, so the order decides whether the document
        # records the time limit or the exception's type name. Phase 2 shipped that defect in
        # the run executor and had to fix it; this is the same handler, with the lesson.
        await store.mark_failed(document_id, SOFT_TIME_LIMIT_EXCEEDED)
        log.warning("ingestion.soft_time_limit")
    except UnsupportedDocumentError as exc:
        # Reached only by a row that did not come through the upload form, which refuses the
        # format immediately. Kept because this is the last line before the vectors.
        await store.mark_failed(document_id, str(exc))
        log.warning("ingestion.unsupported_format", error=str(exc))
    except Exception as exc:
        # Blind on purpose, like ``RunExecutor``'s: there is no failure this module is
        # entitled to let past without leaving the document in a state somebody can read.
        await store.mark_failed(document_id, f"{type(exc).__name__}: {exc}")
        log.exception("ingestion.failed")


# How many passages a search returns, and how close one has to be to count (§5.4.2).
#
# The floor is the load-bearing one. A nearest-neighbour search has no notion of "no answer":
# asked about something the base never mentions, it returns the five least-unrelated passages
# it has, and the model quotes them. The floor is what turns that into an empty result the
# model can report as such.
SEARCH_LIMIT = 5
MIN_SCORE = 0.3


class ChunkSearch(Protocol):
    """The nearest passages to a vector — the one thing search needs from the database.

    Declared beside its consumer like ``KnowledgeStore`` above, and satisfied structurally by
    an implementation that never imports it.
    """

    async def nearest(
        self,
        *,
        dim: int,
        base_ids: list[str],
        vector: list[float],
        limit: int,
        workspace_id: uuid.UUID | None = None,
    ) -> list[Hit]: ...


class KnowledgeSearcher:
    """One question, every base an agent holds, one ranked answer.

    The bases are the caller's rather than this object's: a searcher is built once per worker
    process, and which bases are in play is a property of the agent being run.
    """

    def __init__(self, *, chunks: ChunkSearch, embedder_for: EmbedderFactory) -> None:
        self._chunks = chunks
        self._embedder_for = embedder_for

    async def search(
        self,
        bases: list[KnowledgeBaseRef],
        query: str,
        workspace_id: uuid.UUID | None = None,
    ) -> list[Hit]:
        """The passages worth reading, or an empty list — never an exception for an empty base.

        ``one_embedding`` is consulted here as well as at the association, and the repetition
        is deliberate: the association is where a mixed set is *caught*, and this is where it
        would do damage. Rows can be edited by something other than the form that validated
        them, and a ranking across two vector spaces is wrong in a way no reader can see.
        """
        space = one_embedding(bases)
        if space is None:
            # Unreachable by design — the tool is not offered without a base — and cheap to
            # state, because the alternative is paying a provider to embed a query that will
            # be compared against nothing.
            return []

        provider, model, dim = space
        # ``embed_query``, not ``embed_passages``. The E5 family is trained with a different
        # marker on each side, and using the wrong one degrades retrieval silently — the whole
        # reason ``Embedder`` has two methods (§5.4.2).
        vector = await self._embedder_for(provider, model).embed_query(query)

        hits = await self._chunks.nearest(
            dim=dim,
            base_ids=[base.id for base in bases],
            vector=vector,
            limit=SEARCH_LIMIT,
            workspace_id=workspace_id,
        )
        return [hit for hit in hits if hit.score >= MIN_SCORE]

    async def search_as_json(
        self,
        bases: list[KnowledgeBaseRef],
        query: str,
        workspace_id: uuid.UUID | None = None,
    ) -> str:
        """The same search, in the shape the model reads and the timeline stores.

        One shape, not two: this JSON is exactly the ``retrieval`` payload of §4.6, so the step
        an operator reads is the text the model actually received. Building the payload
        separately in the runtime would let the two drift apart, and the drift would be
        invisible — both would look plausible.

        The query is echoed because the ``ToolMessage`` that carries this result does not:
        without it the timeline would show hits and no question.
        """
        hits = await self.search(bases, query, workspace_id=workspace_id)
        return json.dumps(
            {"query": query, "hits": [hit.model_dump() for hit in hits]}, ensure_ascii=False
        )
