"""Refusals that a machine can read as well as a person.

Every refusal this API issues carries two things from here on: the sentence it always
carried, in English, and a **code** — a short, stable identifier for the *condition*. The
sentence is for whoever is reading a response by hand; the code is for the interface, which
translates it into the operator's language.

**Why the code is a sibling of ``detail`` and not its replacement.** The tidier design is
``{"detail": {"code": …, "message": …}}``, and it breaks every client written against the
first three phases at once — including this project's own web app, which reads ``detail`` as
a string in `lib/forms.ts`. So the body grows a field instead of changing one:

    {"detail": "a tool with that name already exists", "code": "tool_name_taken"}

**Why not translate here.** The project's rule is that everything inside a source file is
English (`CLAUDE.md`), and a server that formats sentences per language needs to know who is
asking — a header, a preference, a fallback chain — for text the interface is better placed
to own. The code is the seam: the API names conditions, the web names them in a language.

**Why an enum rather than string literals at the raise sites.** The web keys a dictionary on
these values, and nothing connects the two repositories. What can be checked on this side is
that the vocabulary is enumerable and well spelled, which is what ``tests/unit/test_api_errors.py``
does. A literal typed at a raise site is a code that exists for exactly one response and
matches no entry anywhere.

``HTTPException`` is deliberately still available and still used for refusals FastAPI itself
raises. A response with no ``code`` is not a fault; it is a refusal nobody has had reason to
name yet, and the web falls back to the sentence.
"""

from __future__ import annotations

from enum import StrEnum

from fastapi import Request
from fastapi.responses import JSONResponse


class ErrorCode(StrEnum):
    """The conditions this API refuses on, named once.

    Grouped by the resource that raises them. A code names the *condition*, not the status:
    ``AGENT_NOT_FOUND`` is a 404 from ``/agents/{id}`` and a 422 from trigger registration —
    same condition, different thing to do about it — and the interface wants one sentence for
    both.
    """

    # --- agents -------------------------------------------------------------------
    AGENT_NOT_FOUND = "agent_not_found"
    AGENT_NOT_ACTIVE = "agent_not_active"
    AGENT_NAME_TAKEN = "agent_name_taken"
    # An edit that would leave the agent in a state a registration would have been refused
    # for. One code for every rule in ``AgentWrite``: a code per rule would be a vocabulary
    # kept in step with a validator list, for refusals an operator reads once and fixes.
    AGENT_INVALID = "agent_invalid"
    # Deleting would take the runs with it (``ON DELETE CASCADE``). Archiving is the answer,
    # and the refusal says so.
    AGENT_HAS_RUNS = "agent_has_runs"
    # --- delegation (§4.3) --------------------------------------------------------
    # Every one of these is refused at registration rather than at the run, because that is
    # where an operator can still fix it: a coordinator built wrong fails minutes later, in
    # the middle of somebody's work, in words about a tool.
    UNKNOWN_SUBAGENTS = "unknown_subagents"
    SUBAGENT_IS_SELF = "subagent_is_self"
    SUBAGENT_DEPTH_EXCEEDED = "subagent_depth_exceeded"
    TOO_MANY_SUBAGENTS = "too_many_subagents"
    SUBAGENT_ALIAS_TAKEN = "subagent_alias_taken"
    SUBAGENT_NOT_ACTIVE = "subagent_not_active"
    # The 409 on deleting an agent somebody delegates to — ``ON DELETE RESTRICT`` refusing to
    # strip a capability from a coordinator that still lists it. The same shape as
    # ``tool_in_use``, and named the same way.
    SUBAGENT_IN_USE = "subagent_in_use"
    # Resuming is for a pause. An archived agent was put away on purpose and is brought back
    # by an edit, which is a different intention and a different button.
    AGENT_ARCHIVED = "agent_archived"
    UNKNOWN_TOOL_IDS = "unknown_tool_ids"
    UNKNOWN_KNOWLEDGE_BASES = "unknown_knowledge_bases"
    MIXED_EMBEDDING_MODELS = "mixed_embedding_models"

    # --- providers ----------------------------------------------------------------
    PROVIDER_NOT_SUPPORTED = "provider_not_supported"
    PROVIDER_NOT_CONFIGURED = "provider_not_configured"
    # Probing spends tokens, so a model the catalogue never offered is refused rather than
    # tried.
    MODEL_NOT_IN_CATALOGUE = "model_not_in_catalogue"
    # In the catalogue, and refused by the vendor anyway. The catalogue says what the code
    # knows how to ask for; this is what a particular key turns out to be entitled to, and the
    # two disagree in practice — the Phase 4 verification found `gemini-2.5-flash` listed,
    # offered by the form, and answered with "no longer available to new users".
    MODEL_UNREACHABLE = "model_unreachable"

    # --- runs ---------------------------------------------------------------------
    RUN_NOT_FOUND = "run_not_found"
    RUN_NOT_QUEUED = "run_not_queued"
    FEEDBACK_NOT_FOUND = "feedback_not_found"
    CURSOR_INVALID = "cursor_invalid"
    # A ``month`` parameter that is not ``YYYY-MM``. Refused rather than answered for the
    # current month: a screen quietly showing a period nobody asked about is worse than an
    # error.
    MONTH_INVALID = "month_invalid"
    # Asked to cancel a run that had already reached a terminal state. Not a fault: the thing
    # the operator wanted has happened, by other means.
    RUN_ALREADY_FINISHED = "run_already_finished"

    # --- tools --------------------------------------------------------------------
    TOOL_NOT_FOUND = "tool_not_found"
    TOOL_NAME_TAKEN = "tool_name_taken"
    TOOL_IN_USE = "tool_in_use"
    # An edit that would leave a registration a create would have been refused for.
    TOOL_INVALID = "tool_invalid"

    # --- channels -----------------------------------------------------------------
    CHANNEL_NOT_FOUND = "channel_not_found"
    CHANNEL_INVALID = "channel_invalid"

    # --- triggers -----------------------------------------------------------------
    TRIGGER_NOT_FOUND = "trigger_not_found"
    TRIGGER_CONFLICT = "trigger_conflict"
    TRIGGER_NOT_A_WEBHOOK = "trigger_not_a_webhook"
    SOURCE_AGENT_NOT_FOUND = "source_agent_not_found"
    SCHEDULE_INVALID = "schedule_invalid"
    FIRING_FAILED = "firing_failed"

    # --- knowledge ----------------------------------------------------------------
    BASE_NOT_FOUND = "base_not_found"
    BASE_NAME_TAKEN = "base_name_taken"
    BASE_IN_USE = "base_in_use"
    EMBEDDING_MODEL_NOT_SUPPORTED = "embedding_model_not_supported"
    # Fixed for the life of a base: every vector in it was computed by that model, and scores
    # from two models are not comparable. The refusal names the only repair there is.
    EMBEDDING_MODEL_IMMUTABLE = "embedding_model_immutable"
    DOCUMENT_NOT_FOUND = "document_not_found"
    DOCUMENT_FORMAT_UNSUPPORTED = "document_format_unsupported"
    DOCUMENT_EMPTY = "document_empty"
    DOCUMENT_TOO_LARGE = "document_too_large"
    DOCUMENTS_PER_BASE_EXCEEDED = "documents_per_base_exceeded"
    INGESTION_NOT_QUEUED = "ingestion_not_queued"
    # Asked to reprocess a document a worker is already reading. Two ingestions of one file
    # would write two sets of chunks, and the search would answer with the same passage twice.
    DOCUMENT_IN_FLIGHT = "document_in_flight"

    # --- webhook ingress ----------------------------------------------------------
    WEBHOOK_NOT_FOUND = "webhook_not_found"
    WEBHOOK_BODY_TOO_LARGE = "webhook_body_too_large"
    WEBHOOK_BODY_NOT_JSON = "webhook_body_not_json"
    # A channel delivery whose signature does not match what the channel's own secret
    # produces over the raw body. Answered with 401: the delivery is unauthenticated, not
    # malformed, and a sender retrying it will get the same answer until it is signed.
    WEBHOOK_SIGNATURE_INVALID = "webhook_signature_invalid"
    # The Meta subscription handshake, refused. Distinct from the code above because the
    # handshake carries no body and therefore no signature — an operator grepping for a
    # signature fault after a failed subscription would be chasing something that cannot
    # exist. 403 rather than 401: there is no credential to re-send, only a token to correct.
    WEBHOOK_VERIFY_TOKEN_INVALID = "webhook_verify_token_invalid"

    # --- threads ------------------------------------------------------------------
    THREAD_NOT_FOUND = "thread_not_found"

    # --- contacts / memory --------------------------------------------------------
    MEMORY_NOT_FOUND = "memory_not_found"
    MEMORY_INVALID = "memory_invalid"

    # --- blueprints ---------------------------------------------------------------
    BLUEPRINT_VALIDATION_FAILED = "blueprint_validation_failed"
    TEMPLATE_NOT_FOUND = "template_not_found"

    # --- solution architect ---------------------------------------------------------
    ARCHITECT_SESSION_NOT_FOUND = "architect_session_not_found"

    # --- auth / rbac --------------------------------------------------------------
    INSUFFICIENT_PERMISSIONS = "insufficient_permissions"
    FORBIDDEN_WORKSPACE_ACCESS = "forbidden_workspace_access"

    # --- members ------------------------------------------------------------------
    MEMBER_NOT_FOUND = "member_not_found"
    MEMBER_ALREADY_EXISTS = "member_already_exists"
    MEMBER_INVALID = "member_invalid"
    CANNOT_REMOVE_LAST_ADMIN = "cannot_remove_last_admin"



class ApiError(Exception):
    """A refusal with a status, a code and a sentence.

    Not a subclass of ``HTTPException``, and that is the whole design: FastAPI registers a
    handler for that class, so inheriting would mean either overriding the framework's
    handler for every refusal or having ours skipped depending on registration order. A
    distinct type gets a distinct handler, and the two coexist.
    """

    def __init__(self, status_code: int, code: ErrorCode, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


async def handle_api_error(request: Request, exc: Exception) -> JSONResponse:
    """Render the refusal. ``exc`` is typed loosely because Starlette's registry is.

    ``add_exception_handler`` types its handlers as ``(Request, Exception) -> Response``, so
    the parameter cannot be narrowed in the signature however narrow the registration is.
    The ``isinstance`` is what recovers the type for the two lines below; it can only fail if
    this handler is registered for a second class, which is the mistake it would then name.
    """
    assert isinstance(exc, ApiError)
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.message, "code": exc.code}
    )
