"""The Celery task that ingests one document, and the composition root of that work.

Like ``tasks.runs``, this is the only place naming the concrete adapters — the mounted volume
for the file, fastembed or OpenAI for the vectors, SQLAlchemy for the store. The service above
holds none of them, which is what lets its tests drive the whole pipeline with doubles and no
model loaded.

**It shares the run queue, deliberately, and that is what the time limit is for.** Separating
queues is Celery configuration that only pays for itself with volume, and this phase has none;
what sharing costs is real, though — a 20 MiB PDF embedded on CPU is minutes during which the
worker is not starting scheduled runs. The mitigations are the prefetch of one, already set
globally, and this task's own soft time limit, which is declared in ``celery_app._config``
rather than here because a decorator argument would read ``Settings`` at import time. If
ingestion ever starves runs in practice, the fix is ``-Q`` and a second worker, not a smaller
limit.

**No ``autoretry_for``.** ``tasks.runs`` has one because a run that failed before its claim is
still pending and a redelivery is a legitimate first execution. Here the claim happens first
and every failure after it is recorded on the document, so a retry would find a document in
``processing``, be refused by ``claim``, and do nothing but occupy a worker. Reprocessing is an
operator action against a document they can see failed — which is the design's answer (§5.4.1)
and the reason the status column exists.
"""

from __future__ import annotations

import asyncio

import structlog
from celery.exceptions import SoftTimeLimitExceeded

from enxame.adapters.embedders import build_embedder
from enxame.adapters.local_storage import LocalStorage
from enxame.config import get_settings
from enxame.db.base import dispose_engine, get_session_factory
from enxame.services.db_knowledge_store import DbKnowledgeStore
from enxame.services.knowledge import ingest_document
from enxame.tasks.celery_app import INGEST_TASK_NAME, celery_app

logger = structlog.get_logger(__name__)


async def _ingest(document_id: str) -> None:
    settings = get_settings()
    try:
        await ingest_document(
            document_id,
            store=DbKnowledgeStore(get_session_factory()),
            files=LocalStorage(settings.knowledge_storage_root),
            # A factory rather than an embedder, because the model is the *base's* (D10) and
            # this process does not know which base until the document is claimed. Building it
            # lazily also keeps a worker that only executes runs from ever loading ONNX.
            embedder_for=lambda provider, model: build_embedder(provider, model, settings),
            # The one Celery type that crosses into the service layer, and it crosses as an
            # argument rather than as an import — see ``ingest_document``.
            soft_time_limit_exceptions=(SoftTimeLimitExceeded,),
        )
    finally:
        # For the reason ``tasks.runs`` disposes it: ``asyncio.run`` builds a fresh event loop
        # per task while ``db.base`` caches the engine in a module global, so without this the
        # *second* document a worker process handles borrows a connection whose transport
        # belongs to a closed loop — and says so as ``RuntimeError: got Future attached to a
        # different loop``, naming nothing that leads back to a pool.
        await dispose_engine()


@celery_app.task(name=INGEST_TASK_NAME)
def ingest_document_task(document_id: str) -> None:
    """Ingest one document. The name is the contract with the API, which enqueues by string."""
    logger.info("ingestion.task_received", document_id=document_id)
    asyncio.run(_ingest(document_id))
