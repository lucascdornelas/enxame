"""Knowledge bases: register one, put documents in it, and search it by hand.

Three decisions live here rather than deeper down, and each is a refusal that has to happen
at the form because everywhere else is too late.

*The embedding model is checked at registration.* ``build_embedder`` refuses an unknown model
and a provider this deployment holds no key for — but it runs in a worker, so without this
check the base registers, documents upload, and every one of them fails minutes later against
a credential the operator never set.

*The document's format and size are checked before it is stored.* §5.4.1 is explicit that an
unsupported format is refused at registration and not in the task: accepted here it becomes a
document in ``failed`` with a message this route could have given immediately, plus a file on
the volume nothing will ever read.

*The file is written before the row, and the row is committed before the task is published.*
The order is the same one ``routes.agents`` uses for a run, for the same reason — a worker can
claim the document before this transaction closes — and it has the same consequence: a publish
that fails leaves a durable row no worker will ever see, so this module owns getting it out of
``pending``.

**Changing a base's embedding model is destructive** (§4.5): every vector already stored was
computed by the old model, and cosine distances across the two are not comparable, so the
whole base would have to be reprocessed. This module therefore offers no way to do it. A base
registered on the wrong model is deleted and created again, which is the same amount of
reprocessing stated honestly.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Query, UploadFile, status
from sqlalchemy.exc import IntegrityError

from enxame.adapters.embedders import (
    EmbeddingModelNotSupportedError,
    EmbeddingProviderNotConfiguredError,
    UnsupportedEmbeddingProviderError,
    build_embedder,
    dimensions_of,
)
from enxame.adapters.local_storage import LocalStorage
from enxame.adapters.text_extraction import SUPPORTED_EXTENSIONS, is_supported
from enxame.api.deps import SessionDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    DocumentList,
    DocumentOut,
    KnowledgeBaseCreate,
    KnowledgeBaseList,
    KnowledgeBaseOut,
    KnowledgeBasePatch,
    SearchResponse,
)
from enxame.config import get_settings
from enxame.db.base import get_session_factory
from enxame.db.models import DocumentRow, KnowledgeBaseRow
from enxame.db.repositories import (
    DocumentRepository,
    KnowledgeBaseRepository,
    to_knowledge_base,
)
from enxame.domain.models import DocumentStatus
from enxame.services.db_knowledge_search import DbChunkSearch
from enxame.services.knowledge import KnowledgeSearcher

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/knowledge-bases", tags=["knowledge"])

BASE_NOT_FOUND = "knowledge base not found"

#: The columns of a base that are fixed once it holds a single vector (§4.5, D4 of Phase 3).
EMBEDDING_FIELDS = frozenset({"embedding_provider", "embedding_model", "embedding_dim"})

#: The statuses that mean a worker already holds this document, or is about to.
IN_FLIGHT_STATUSES = frozenset({str(DocumentStatus.PENDING), str(DocumentStatus.PROCESSING)})
DOCUMENT_NOT_FOUND = "document not found"

# Stored on the document and returned to the caller, deliberately the same sentence — the row
# is where an operator looks afterwards, and it should not describe the failure differently
# from the response that reported it. Same choice as ``routes.agents.RUN_NOT_QUEUED``.
INGESTION_NOT_QUEUED = "the ingestion could not be queued: the task broker did not accept it"


def enqueue_ingestion(document_id: str) -> None:
    """Publish the document to the worker's queue.

    The import is inside for the reason ``routes.agents.enqueue_run``'s is: ``tasks.ingestion``
    is a composition root, and importing it at module level would build the worker's runtime
    inside the web process — which never ingests anything. Naming it at module level gives
    every test one seam to replace without importing Celery at all.
    """
    from enxame.tasks.ingestion import ingest_document_task

    ingest_document_task.delay(document_id)


def _out(row: KnowledgeBaseRow, document_count: int) -> KnowledgeBaseOut:
    return KnowledgeBaseOut(
        id=str(row.id),
        name=row.name,
        description=row.description,
        embedding_provider=row.embedding_provider,
        embedding_model=row.embedding_model,
        embedding_dim=row.embedding_dim,
        document_count=document_count,
        created_at=row.created_at,
    )


def _document_out(row: DocumentRow) -> DocumentOut:
    return DocumentOut(
        id=str(row.id),
        filename=row.filename,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        status=row.status,
        error=row.error,
        chunk_count=row.chunk_count,
        created_at=row.created_at,
    )


async def _require(session: SessionDep, base_id: uuid.UUID) -> KnowledgeBaseRow:
    row = await KnowledgeBaseRepository(session).get(base_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.BASE_NOT_FOUND, BASE_NOT_FOUND)
    return row


@router.get("", response_model=KnowledgeBaseList)
async def list_bases(session: SessionDep) -> KnowledgeBaseList:
    rows = await KnowledgeBaseRepository(session).list_with_counts()
    return KnowledgeBaseList(items=[_out(row, count) for row, count in rows])


@router.post("", response_model=KnowledgeBaseOut, status_code=status.HTTP_201_CREATED)
async def create_base(payload: KnowledgeBaseCreate, session: SessionDep) -> KnowledgeBaseOut:
    """Register a base on an embedding model this deployment can actually call."""
    settings = get_settings()
    try:
        # Both in one place: the width comes from the registry, and building the embedder is
        # what proves the provider is configured. Neither is deferred to the first ingestion,
        # which is a worker's failure against a file the operator has already uploaded.
        dimensions = dimensions_of(payload.embedding_provider, payload.embedding_model)
        build_embedder(payload.embedding_provider, payload.embedding_model, settings)
    except (
        UnsupportedEmbeddingProviderError,
        EmbeddingModelNotSupportedError,
        EmbeddingProviderNotConfiguredError,
    ) as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.EMBEDDING_MODEL_NOT_SUPPORTED,
            str(exc),
        ) from exc

    try:
        row = await KnowledgeBaseRepository(session).create(
            name=payload.name,
            description=payload.description,
            embedding_provider=payload.embedding_provider,
            embedding_model=payload.embedding_model,
            embedding_dim=dimensions,
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.BASE_NAME_TAKEN,
            "a knowledge base with that name already exists",
        ) from exc

    return _out(row, 0)


@router.patch("/{base_id}", response_model=KnowledgeBaseOut)
async def patch_base(
    base_id: uuid.UUID, payload: KnowledgeBasePatch, session: SessionDep
) -> KnowledgeBaseOut:
    """Rename a base, or rewrite what the agent reads before deciding to search it.

    Two fields, and the two that are missing are the point. Phase 3 shipped no edit route on
    the grounds that the embedding model cannot move (D4) — which left the name and the
    description unfixable as a side effect, and made ``DELETE`` the only lever on a base
    registered under a typo. That takes every document and every vector with it.

    Naming an embedding field here is refused rather than dropped: ``extra="forbid"`` on the
    model catches the field, and the handler answers with the one repair that exists.
    """
    row = await _require(session, base_id)
    changes = payload.model_dump(exclude_unset=True)

    fixed = sorted(EMBEDDING_FIELDS & set(changes))
    if fixed:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.EMBEDDING_MODEL_IMMUTABLE,
            f"{', '.join(fixed)} cannot be changed: every vector in this base was computed "
            "by the current model, and scores from two models are not comparable. "
            "Delete the base and upload the documents again.",
        )

    for field, value in changes.items():
        setattr(row, field, value)

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.BASE_NAME_TAKEN,
            "a knowledge base with that name already exists",
        ) from exc

    count = await DocumentRepository(session).count(base_id)
    return _out(row, count)


@router.delete("/{base_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_base(base_id: uuid.UUID, session: SessionDep) -> None:
    """Remove a base, its documents, their chunks and their files.

    Also the only way to correct a base registered on the wrong embedding model — see the
    module docstring on why there is no route that edits one.
    """
    row = await _require(session, base_id)
    documents = await DocumentRepository(session).list(base_id)

    try:
        await KnowledgeBaseRepository(session).delete(row)
        await session.commit()
    except IntegrityError as exc:
        # ``agent_knowledge_bases`` references the base with ON DELETE RESTRICT, so the
        # database refuses rather than quietly stripping a capability from every agent that
        # holds it — which would go on describing a search it can no longer perform.
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.BASE_IN_USE,
            "the knowledge base is in use by an agent",
        ) from exc

    # After the commit, and only for a delete that succeeded. The rows are gone either way
    # from the operator's point of view, and a file removed before a refused delete would
    # leave documents pointing at nothing.
    await _remove_files(documents)


async def _remove_files(documents: list[DocumentRow]) -> None:
    """Delete the stored files, tolerating every one of them being already gone.

    The database is the record of what exists; the volume is derived from it. A file that
    cannot be removed is leaked bytes, which is worth a log line and not worth failing a
    delete that has already happened.
    """
    storage = LocalStorage(get_settings().knowledge_storage_root)
    for document in documents:
        try:
            await storage.delete(document.storage_path)
        except OSError as exc:
            logger.warning("knowledge.file_not_removed", path=document.storage_path, error=str(exc))


@router.get("/{base_id}/documents", response_model=DocumentList)
async def list_documents(base_id: uuid.UUID, session: SessionDep) -> DocumentList:
    """What is in the base and how far each file got.

    The status per document is what makes ingestion observable at all: without it a PDF that
    failed extraction is indistinguishable from one still being processed, and the base
    answers an empty search with no explanation — which reads as the base being wrong.
    """
    await _require(session, base_id)
    rows = await DocumentRepository(session).list(base_id)
    return DocumentList(items=[_document_out(row) for row in rows])


@router.post(
    "/{base_id}/documents", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED
)
async def upload_document(base_id: uuid.UUID, file: UploadFile, session: SessionDep) -> DocumentOut:
    """Accept a file, store it, and queue its ingestion.

    202 rather than 201: what exists when this returns is a document row in ``pending``. The
    passages it will be searched by do not exist yet, and saying 201 would claim they do.
    """
    settings = get_settings()
    await _require(session, base_id)

    filename = file.filename or ""
    if not is_supported(filename):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.DOCUMENT_FORMAT_UNSUPPORTED,
            f"this platform cannot read {filename or 'that file'}: "
            f"supported formats are {', '.join(SUPPORTED_EXTENSIONS)}",
        )

    documents = DocumentRepository(session)
    if await documents.count(base_id) >= settings.documents_per_base:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.DOCUMENTS_PER_BASE_EXCEEDED,
            f"this knowledge base already holds {settings.documents_per_base} documents",
        )

    data = await _read_capped(file, settings.document_max_bytes)
    if not data:
        # It can only ever end as ``failed`` — there is nothing to extract — so the operator
        # is told now rather than by a row in a list minutes later.
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.DOCUMENT_EMPTY, "the file is empty"
        )

    storage = LocalStorage(settings.knowledge_storage_root)
    # The file first: a row pointing at a file that was never written fails ingestion for a
    # missing file, which is a worse thing to debug than a file with no row.
    stored_path = await storage.write(data, suffix=_suffix(filename))

    row = await documents.create(
        knowledge_base_id=base_id,
        filename=filename,
        content_type=file.content_type or "application/octet-stream",
        size_bytes=len(data),
        storage_path=stored_path,
        status=str(DocumentStatus.PENDING),
    )
    await session.commit()
    document_id = str(row.id)

    try:
        enqueue_ingestion(document_id)
    except Exception as exc:
        # The row is committed and no worker will ever see it, so ``pending`` here would be
        # indistinguishable from a queue that is merely busy. Marked failed through a second
        # transaction, then reported as a 503 — the request did not succeed, and the caller
        # should retry rather than wait.
        logger.exception("knowledge.ingestion_not_queued", document_id=document_id)
        await DocumentRepository(session).mark_failed(row.id, INGESTION_NOT_QUEUED)
        await session.commit()
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            ErrorCode.INGESTION_NOT_QUEUED,
            INGESTION_NOT_QUEUED,
        ) from exc

    return _document_out(row)


def _suffix(filename: str) -> str:
    """The extension, carried onto the stored name so a human browsing the volume can tell
    what a file is. Nothing reads it back: the format is decided from ``documents.filename``."""
    _, dot, extension = filename.rpartition(".")
    return f".{extension.lower()}" if dot else ""


async def _read_capped(file: UploadFile, limit: int) -> bytes:
    """The file's bytes, or a 413 raised before the whole of it is held in memory.

    Read in chunks with a running total rather than in one call, so a file well over the
    ceiling costs one chunk of memory instead of all of it. What this does *not* do is stop
    the transfer: by the time a handler runs, Starlette has already received and spooled the
    multipart body. The honest description of this limit is therefore "what the process will
    hold and the worker will be asked to embed", not "what the socket will accept".
    """
    chunks: list[bytes] = []
    size = 0
    while chunk := await file.read(64 * 1024):
        size += len(chunk)
        if size > limit:
            raise ApiError(
                status.HTTP_413_CONTENT_TOO_LARGE,
                ErrorCode.DOCUMENT_TOO_LARGE,
                f"the file is larger than the {limit} byte ceiling",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.delete("/{base_id}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(base_id: uuid.UUID, document_id: uuid.UUID, session: SessionDep) -> None:
    """Remove one document, its chunks (by cascade) and its file.

    Reprocessing a document is uploading it again (§5.4.1), so without this a base fills with
    the failures somebody already corrected.
    """
    await _require(session, base_id)
    documents = DocumentRepository(session)
    row = await documents.get(document_id)
    # The base is in the ``WHERE`` as well as the id: a document addressed through a base it
    # does not belong to is not found, rather than deleted from somewhere else.
    if row is None or row.knowledge_base_id != base_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.DOCUMENT_NOT_FOUND, DOCUMENT_NOT_FOUND)

    await documents.delete(row)
    await session.commit()
    await _remove_files([row])


@router.post(
    "/{base_id}/documents/{document_id}/reingest",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reingest_document(
    base_id: uuid.UUID, document_id: uuid.UUID, session: SessionDep
) -> DocumentOut:
    """Read a document again, from the file already on the volume.

    The repair the interface could not offer. Phase 3 shipped with exactly one recovery for a
    failed ingestion — upload the file again — and that is worse than it sounds: the bytes are
    already stored and the row already points at them, so a second upload writes a second copy
    under a second generated name and orphans the first. Nothing on the screen said so either.

    The case it exists for is ``worker_lost``: a process died mid-ingestion, nothing was wrong
    with the file, and re-reading the same bytes is the whole repair. A ``ready`` document is
    accepted too — a base whose chunking or embedding model changed is re-read the same way —
    and the chunks are replaced rather than added to, which is ``ingest_document``'s existing
    behaviour rather than something this route arranges.

    202 for the reason the upload is 202: what exists when this returns is a row in
    ``pending``. Refused only while a worker already holds it, because two ingestions of one
    document write two sets of chunks and the search then answers with the same passage twice.
    """
    await _require(session, base_id)
    documents = DocumentRepository(session)
    row = await documents.get(document_id)
    # The base is in the check as well as the id, like the delete: a document addressed
    # through a base it does not belong to is not found, rather than acted on elsewhere.
    if row is None or row.knowledge_base_id != base_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.DOCUMENT_NOT_FOUND, DOCUMENT_NOT_FOUND)

    if row.status in IN_FLIGHT_STATUSES:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.DOCUMENT_IN_FLIGHT,
            f"this document is already {row.status}: wait for it to finish, "
            "or let the tick sweep it if its worker is gone",
        )

    row.status = str(DocumentStatus.PENDING)
    # The old error goes with the status. A row reading ``pending`` beside the reason it
    # failed last time is a row an operator reads as still broken.
    row.error = None
    await session.commit()

    try:
        enqueue_ingestion(str(document_id))
    except Exception as exc:
        # The same recovery the upload makes, and for the same reason: the row is committed
        # and no worker will ever see it, so ``pending`` here is indistinguishable from a
        # queue that is merely busy.
        logger.exception("knowledge.reingestion_not_queued", document_id=str(document_id))
        await DocumentRepository(session).mark_failed(row.id, INGESTION_NOT_QUEUED)
        await session.commit()
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            ErrorCode.INGESTION_NOT_QUEUED,
            INGESTION_NOT_QUEUED,
        ) from exc

    return _document_out(row)


@router.get("/{base_id}/search", response_model=SearchResponse)
async def search_base(
    base_id: uuid.UUID,
    session: SessionDep,
    query: Annotated[str, Query(min_length=1)],
) -> SearchResponse:
    """Search one base by hand — the route that tells a bad base from a bad agent.

    Without it, "the agent did not use my documents" has two explanations that look identical
    from the outside: nothing matched, or the agent never thought to search. This answers the
    first one directly.

    The same searcher the agent's tool uses, over the same floor and the same limit, so what
    an operator sees here is what the agent would have seen.
    """
    row = await _require(session, base_id)
    base = to_knowledge_base(row)

    settings = get_settings()
    searcher = KnowledgeSearcher(
        chunks=DbChunkSearch(get_session_factory()),
        embedder_for=lambda provider, model: build_embedder(provider, model, settings),
    )
    hits = await searcher.search([base], query)
    return SearchResponse(query=query, hits=hits)
