/**
 * What the knowledge screen has to decide before it can render anything.
 *
 * Ingestion is the one thing in this product that happens *after* the operator's request
 * returns. A document's row is the only report of it, so how that row reads is the whole
 * observability of the feature: `pending` and `failed` look identical from outside the
 * system, and the repair for one is to wait while the repair for the other is to open the
 * file.
 *
 * The upload refusals are duplicated from the API on purpose. It refuses the same things —
 * it must, since it is reachable without this page — but only after the bytes have crossed
 * the network and been spooled by two processes. Refusing a 20 MiB file here costs nothing
 * and answers instantly.
 */

import type { KnowledgeDocument } from "./api";

/** The formats `adapters.text_extraction` has an extractor for. */
export const SUPPORTED_EXTENSIONS = [".docx", ".markdown", ".md", ".pdf", ".txt"] as const;

/** `DOCUMENT_MAX_BYTES` (§7.3.4). */
export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;

/** Statuses that mean the worker is done with this document, whatever the outcome. */
const SETTLED = new Set(["ready", "failed"]);

export type IngestionTone = "good" | "bad" | "waiting";

/**
 * What happened to a document, as data rather than as a sentence.
 *
 * Same rule as `FieldProblem` in `forms.ts`: this module is pure and is imported by both
 * halves of the app, so it names conditions and `i18n/errors.ts` words them. `failed`
 * carries the API's own `error` string, which is written by the ingestion pipeline and is
 * English by the same project rule that keeps the rest of the source English.
 */
export type IngestionDetail =
  | { reason: "passages"; count: number }
  | { reason: "failedWithReason"; error: string }
  | { reason: "failedWithoutReason" }
  | { reason: "queued" }
  | { reason: "embedding" }
  | { reason: "unknown" };

export type DescribedIngestion = {
  /** The status itself, shown as it is stored so it can be searched for in a log. */
  label: string;
  /** What happened, or what is being waited on. */
  detail: IngestionDetail;
  tone: IngestionTone;
};

/**
 * How far this document got, in the words an operator can act on.
 *
 * An unknown status — a row written by a newer API — is shown as it is and treated as
 * unfinished. Falling through to "ready" would claim something false about a document
 * nobody can search; dropping it would hide the row entirely.
 */
export function describeIngestion(document: KnowledgeDocument): DescribedIngestion {
  switch (document.status) {
    case "ready":
      return {
        label: "ready",
        // The chunk count is the only evidence the file was actually read. A PDF whose text
        // layer covers one page of five ingests successfully and then answers from a fifth
        // of itself, and this number is where that shows.
        detail: { reason: "passages", count: document.chunk_count },
        tone: "good",
      };
    case "failed":
      return {
        label: "failed",
        detail:
          document.error === null
            ? { reason: "failedWithoutReason" }
            : { reason: "failedWithReason", error: document.error },
        tone: "bad",
      };
    case "pending":
      return { label: "pending", detail: { reason: "queued" }, tone: "waiting" };
    case "processing":
      return { label: "processing", detail: { reason: "embedding" }, tone: "waiting" };
    default:
      return { label: document.status, detail: { reason: "unknown" }, tone: "waiting" };
  }
}

/**
 * Whether anything here is still being worked on, and the page should look again.
 *
 * An unknown status counts as in flight, which is the safe direction: one extra request
 * against a screen that never updates and gives no sign that it has stopped.
 */
export function isStillIngesting(documents: KnowledgeDocument[]): boolean {
  return documents.some((document) => !SETTLED.has(document.status));
}

/** Why this file will not be accepted, or `null` when it will. */
export type UploadRefusal =
  | { reason: "unsupportedFormat"; extension: string }
  | { reason: "empty" }
  | { reason: "tooLarge"; size: number; ceiling: number };

export function refuseUpload(file: File): UploadRefusal | null {
  const extension = extensionOf(file.name);
  if (!SUPPORTED_EXTENSIONS.includes(extension as (typeof SUPPORTED_EXTENSIONS)[number])) {
    return { reason: "unsupportedFormat", extension };
  }
  if (file.size === 0) return { reason: "empty" };
  if (file.size > MAX_UPLOAD_BYTES) {
    return { reason: "tooLarge", size: file.size, ceiling: MAX_UPLOAD_BYTES };
  }
  return null;
}

function extensionOf(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot === -1 ? "" : filename.slice(dot).toLowerCase();
}
