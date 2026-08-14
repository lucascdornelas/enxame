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

export type DescribedIngestion = {
  /** The status itself, shown as it is stored so it can be searched for in a log. */
  label: string;
  /** The sentence beside it: what happened, or what is being waited on. */
  detail: string;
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
        detail: `${document.chunk_count} searchable ${document.chunk_count === 1 ? "passage" : "passages"}`,
        tone: "good",
      };
    case "failed":
      return {
        label: "failed",
        detail: document.error ?? "the ingestion failed without recording a reason",
        tone: "bad",
      };
    case "pending":
      return { label: "pending", detail: "queued — waiting for a worker", tone: "waiting" };
    case "processing":
      return { label: "processing", detail: "being read and embedded", tone: "waiting" };
    default:
      return { label: document.status, detail: "in progress", tone: "waiting" };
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
export function refuseUpload(file: File): string | null {
  const extension = extensionOf(file.name);
  if (!SUPPORTED_EXTENSIONS.includes(extension as (typeof SUPPORTED_EXTENSIONS)[number])) {
    return `this platform cannot read ${extension || "a file with no extension"}: supported formats are ${SUPPORTED_EXTENSIONS.join(", ")}`;
  }
  if (file.size === 0) return "the file is empty";
  if (file.size > MAX_UPLOAD_BYTES) {
    return `the file is ${formatBytes(file.size)}, over the ${formatBytes(MAX_UPLOAD_BYTES)} ceiling`;
  }
  return null;
}

function extensionOf(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot === -1 ? "" : filename.slice(dot).toLowerCase();
}

/** A size a person can compare at a glance. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * A similarity as a percentage.
 *
 * The scale is cosine similarity with a floor at 0.3, so two decimal places of a fraction is
 * the same information with more punctuation in it.
 */
export function formatScore(score: number): string {
  return `${Math.round(score * 100)}%`;
}
