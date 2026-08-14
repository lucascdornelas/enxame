/**
 * The logic behind the knowledge screen: what a document's status means, whether the page
 * should keep looking, and which files are worth sending at all.
 *
 * All of it is here rather than in the components for the reason the rest of `lib` is: this
 * repository has no component test harness, so anything expressed as JSX is asserted by
 * nobody. What a status *means* is the part an operator acts on.
 */

import { describe, expect, test } from "vitest";

import type { KnowledgeDocument } from "./api";
import { MAX_UPLOAD_BYTES, describeIngestion, isStillIngesting, refuseUpload } from "./knowledge";

function document(overrides: Partial<KnowledgeDocument> = {}): KnowledgeDocument {
  return {
    id: "d1",
    filename: "runbook.md",
    content_type: "text/markdown",
    size_bytes: 2048,
    status: "ready",
    error: null,
    chunk_count: 4,
    created_at: "2026-08-14T10:00:00Z",
    ...overrides,
  };
}

describe("what a document's status means", () => {
  test("a ready document says how much of it is searchable", () => {
    // The chunk count is the only evidence the file was actually read. A PDF whose text
    // layer is one page of five ingests successfully and answers from a fifth of itself.
    const described = describeIngestion(document({ status: "ready", chunk_count: 4 }));

    expect(described.label).toBe("ready");
    expect(described.detail).toEqual({ reason: "passages", count: 4 });
    expect(described.tone).toBe("good");
  });

  test("a failed document leads with why", () => {
    const described = describeIngestion(
      document({ status: "failed", error: "no text could be extracted", chunk_count: 0 }),
    );

    expect(described.tone).toBe("bad");
    expect(described.detail).toEqual({
      reason: "failedWithReason",
      error: "no text could be extracted",
    });
  });

  test("a failure with no recorded reason still says something", () => {
    // `error` is nullable and a row written by something other than the pipeline may have
    // none. "failed" with an empty line beside it reads as a rendering bug.
    const described = describeIngestion(document({ status: "failed", error: null }));

    // A distinct reason rather than an empty string: "failed" with a blank line beside it
    // reads as a rendering bug, and the interface has a sentence for this one.
    expect(described.detail).toEqual({ reason: "failedWithoutReason" });
  });

  test("a pending document is waiting on a worker, not on the operator", () => {
    // The distinction the whole status column exists for: pending looks identical to failed
    // from outside, and the repair is completely different — one is waiting, one is over.
    const described = describeIngestion(document({ status: "pending", chunk_count: 0 }));

    expect(described.tone).toBe("waiting");
    expect(described.detail).toEqual({ reason: "queued" });
  });

  test("a processing document says the work has started", () => {
    const described = describeIngestion(document({ status: "processing", chunk_count: 0 }));

    expect(described.tone).toBe("waiting");
  });

  test("a status this version does not know is shown rather than hidden", () => {
    // A base written by a newer API. Falling through to "ready" would claim something false;
    // falling through to nothing would drop the row from the list.
    const described = describeIngestion(document({ status: "reindexing" }));

    expect(described.label).toBe("reindexing");
    expect(described.tone).toBe("waiting");
  });
});

describe("whether the page should keep looking", () => {
  test("a document still being worked on keeps the page polling", () => {
    expect(isStillIngesting([document({ status: "ready" }), document({ status: "pending" })])).toBe(
      true,
    );
  });

  test("nothing in flight stops the polling", () => {
    // Polling for ever is a page that never idles, on a screen an operator leaves open.
    expect(isStillIngesting([document({ status: "ready" }), document({ status: "failed" })])).toBe(
      false,
    );
  });

  test("an empty base is not waiting for anything", () => {
    expect(isStillIngesting([])).toBe(false);
  });

  test("an unknown status counts as in flight", () => {
    // The safe direction: one more poll costs a request, while treating an unfinished state
    // as finished leaves a screen that never updates and no way to tell.
    expect(isStillIngesting([document({ status: "reindexing" })])).toBe(true);
  });
});

describe("which files are worth sending", () => {
  test("a supported file is accepted", () => {
    expect(refuseUpload(new File(["x"], "runbook.md"))).toBeNull();
  });

  test("the extension check ignores case", () => {
    expect(refuseUpload(new File(["x"], "REPORT.PDF"))).toBeNull();
  });

  test("a format the platform cannot read is refused by name", () => {
    // The same refusal the API makes, said before a 20 MiB upload rather than after it. The
    // extension travels with the refusal so the sentence can name it in either language.
    expect(refuseUpload(new File(["x"], "archive.zip"))).toEqual({
      reason: "unsupportedFormat",
      extension: ".zip",
    });
  });

  test("a file with no extension is refused", () => {
    expect(refuseUpload(new File(["x"], "runbook"))).not.toBeNull();
  });

  test("an empty file is refused before it is sent", () => {
    expect(refuseUpload(new File([], "runbook.md"))).toEqual({ reason: "empty" });
  });

  test("a file over the ceiling is refused here rather than after the upload", () => {
    // The API refuses it too — but only after the whole body has crossed the network and
    // been spooled by two processes. This is the same number said before that happens.
    const oversized = new File([new Uint8Array(MAX_UPLOAD_BYTES + 1)], "runbook.md");

    expect(refuseUpload(oversized)).toEqual({
      reason: "tooLarge",
      size: MAX_UPLOAD_BYTES + 1,
      ceiling: MAX_UPLOAD_BYTES,
    });
  });
});
