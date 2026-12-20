/**
 * A failure, said in the operator's language.
 *
 * Three tables, and each has a fallback that is deliberately not blank:
 *
 * - `CODE_MESSAGES` maps the API's error codes (`api/errors.py`) to dictionary keys. A code
 *   with no entry falls back to the API's own English sentence, which is what a refusal
 *   nobody has translated yet still has to say. Adding a condition to the API and forgetting
 *   this table therefore degrades to English rather than to nothing.
 * - `FIELD_LABELS` maps an API field name to the label the form shows for it, so a refusal
 *   names the box on screen rather than the JSON key underneath it. A field with no entry is
 *   named as it arrived.
 * - the `switch` over `FieldProblem` has no fallback and needs none: the union is closed, so
 *   a new reason is a compile error here, which is the one place it should be.
 *
 * This is the whole reason the API grew a code. The sentence is English by policy — the
 * project keeps its source in one language — and a sentence is not something a dictionary
 * can look up; a code is.
 */

import type { Failure } from "@/lib/forms";
import { SUPPORTED_EXTENSIONS, type IngestionDetail, type UploadRefusal } from "@/lib/knowledge";

import type { MessageKey } from "./dictionaries";
import { formatBytes } from "./format";
import type { Locale } from "./locale";

/** `t` already bound to a dictionary. Server pages bind theirs; client components use `useI18n`. */
export type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

const CODE_MESSAGES: Record<string, MessageKey> = {
  agent_not_found: "error.code.agentNotFound",
  agent_not_active: "error.code.agentNotActive",
  agent_name_taken: "error.code.agentNameTaken",
  unknown_tool_ids: "error.code.unknownToolIds",
  unknown_knowledge_bases: "error.code.unknownKnowledgeBases",
  mixed_embedding_models: "error.code.mixedEmbeddingModels",
  run_not_found: "error.code.runNotFound",
  run_not_queued: "error.code.runNotQueued",
  feedback_not_found: "error.code.feedbackNotFound",
  memory_not_found: "error.code.memoryNotFound",
  memory_invalid: "error.code.memoryInvalid",
  cursor_invalid: "error.code.cursorInvalid",
  tool_not_found: "error.code.toolNotFound",
  tool_name_taken: "error.code.toolNameTaken",
  tool_in_use: "error.code.toolInUse",
  trigger_not_found: "error.code.triggerNotFound",
  trigger_conflict: "error.code.triggerConflict",
  trigger_not_a_webhook: "error.code.triggerNotAWebhook",
  source_agent_not_found: "error.code.sourceAgentNotFound",
  schedule_invalid: "error.code.scheduleInvalid",
  firing_failed: "error.code.firingFailed",
  base_not_found: "error.code.baseNotFound",
  base_name_taken: "error.code.baseNameTaken",
  base_in_use: "error.code.baseInUse",
  embedding_model_not_supported: "error.code.embeddingModelNotSupported",
  document_not_found: "error.code.documentNotFound",
  document_format_unsupported: "error.code.documentFormatUnsupported",
  document_empty: "error.code.documentEmpty",
  document_too_large: "error.code.documentTooLarge",
  documents_per_base_exceeded: "error.code.documentsPerBaseExceeded",
  ingestion_not_queued: "error.code.ingestionNotQueued",
  webhook_not_found: "error.code.webhookNotFound",
  webhook_body_too_large: "error.code.webhookBodyTooLarge",
  webhook_body_not_json: "error.code.webhookBodyNotJson",
  model_unreachable: "error.code.modelUnreachable",
  unknown_subagents: "error.code.unknownSubagents",
  subagent_is_self: "error.code.subagentIsSelf",
  subagent_depth_exceeded: "error.code.subagentDepthExceeded",
  too_many_subagents: "error.code.tooManySubagents",
  subagent_alias_taken: "error.code.subagentAliasTaken",
  subagent_not_active: "error.code.subagentNotActive",
  subagent_in_use: "error.code.subagentInUse",
};

const FIELD_LABELS: Record<string, MessageKey> = {
  name: "field.name",
  objective: "field.objective",
  agent: "field.agent",
  expression: "field.expression",
  config: "field.config",
  input_schema: "field.inputSchema",
  cron_expression: "field.cronExpression",
  timezone: "field.timezone",
  source_agent: "field.sourceAgent",
  on_status: "field.onStatus",
};

const JSON_KINDS: Record<string, MessageKey> = {
  array: "error.json.array",
  null: "error.json.null",
  string: "error.json.string",
  number: "error.json.number",
  boolean: "error.json.boolean",
};

/** The API's sentence, translated when we have a word for the condition it names. */
function refusal(detail: string, code: string | undefined, t: Translate): string {
  const key = code ? CODE_MESSAGES[code] : undefined;
  return key ? t(key) : detail;
}

/** The name of the box to fix, as the form labels it. */
function fieldLabel(field: string, t: Translate): string {
  const key = FIELD_LABELS[field];
  return key ? t(key) : field;
}

/**
 * What the operator reads. One wording per source, so no form can word a refusal its own way.
 *
 * The whole sentence is built from one key per case rather than by concatenating a label and
 * a phrase: word order is not shared between languages, and `${field} ${problem}` is an
 * English assumption dressed as string handling.
 */
export function describeFailure(failure: Failure, t: Translate): string {
  switch (failure.source) {
    case "field": {
      const field = fieldLabel(failure.field, t);
      switch (failure.problem.reason) {
        case "invalidJson":
          return t("error.field.invalidJson", { field, detail: failure.problem.detail });
        case "notAnObject": {
          const kind = JSON_KINDS[failure.problem.found];
          return t("error.field.notAnObject", {
            field,
            // The token itself when the dictionary has no word for it — a JSON value of a
            // type nobody anticipated still has to name what it was.
            found: kind ? t(kind) : failure.problem.found,
          });
        }
        case "required":
          return t("error.field.required", { field });
        case "requiredObjective":
          return t("error.field.requiredObjective", { field });
        case "requiredExpression":
          return t("error.field.requiredExpression", { field });
        case "requiredCron":
          return t("error.field.requiredCron", { field });
        case "requiredTimezone":
          return t("error.field.requiredTimezone", { field });
        case "requiredSourceAgent":
          return t("error.field.requiredSourceAgent", { field });
        case "requiredStatus":
          return t("error.field.requiredStatus", { field });
      }
    }
    case "server":
      // The status is in the text, not only on the error object: 409 "already exists" and
      // 422 "url must be absolute" are both refusals, and the number is what tells an
      // operator whether to change the name or the value.
      return t("error.serverRefusal", {
        status: failure.status,
        detail: refusal(failure.detail, failure.code, t),
      });
    case "transport":
      return t("error.transport", { detail: failure.detail });
  }
}

/**
 * How far a document got, said in the operator's language.
 *
 * The `error` of a failed ingestion is carried through as it arrived: the pipeline wrote it
 * (`services/knowledge.py`), it is English by the same rule that keeps the source English,
 * and it is the specific half — "no text could be extracted" is what tells an operator their
 * PDF is a scan.
 */
export function describeIngestion(detail: IngestionDetail, t: Translate): string {
  switch (detail.reason) {
    case "passages":
      return t("knowledge.passages", { count: detail.count });
    case "failedWithReason":
      return detail.error;
    case "failedWithoutReason":
      return t("knowledge.failedWithoutReason");
    case "queued":
      return t("knowledge.queued");
    case "embedding":
      return t("knowledge.embedding");
    case "unknown":
      return t("knowledge.inProgress");
  }
}

/** Why a file will not be sent, said before it crosses the network. */
export function describeRefusal(
  refusal: UploadRefusal,
  t: Translate,
  locale: Locale,
): string {
  switch (refusal.reason) {
    case "unsupportedFormat":
      return t("knowledge.unsupportedFormat", {
        // A file named `runbook` has no extension to quote, and quoting the empty string
        // would produce a sentence with a hole in it.
        extension: refusal.extension || t("knowledge.noExtension"),
        supported: SUPPORTED_EXTENSIONS.join(", "),
      });
    case "empty":
      return t("knowledge.emptyFile");
    case "tooLarge":
      return t("knowledge.tooLarge", {
        size: formatBytes(refusal.size, locale),
        ceiling: formatBytes(refusal.ceiling, locale),
      });
  }
}
