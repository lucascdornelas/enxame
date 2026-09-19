"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useI18n } from "@/i18n/context";
import { describeFailure, describeIngestion, describeRefusal } from "@/i18n/errors";
import { formatBytes, formatScore } from "@/i18n/format";
import { api, type KnowledgeBase, type KnowledgeDocument, type SearchResult } from "@/lib/api";
import { failureFrom } from "@/lib/forms";
import {
  SUPPORTED_EXTENSIONS,
  describeIngestion as ingestionOf,
  isStillIngesting,
  refuseUpload,
} from "@/lib/knowledge";
import { useCurrentMember } from "@/lib/use-current-member";

import { BaseForm } from "./base-form";

/** How often to look again while a document is still being worked on. */
const POLL_MS = 2000;

/**
 * How an ingestion state reads, in the vocabulary the rest of the interface uses.
 *
 * `good` is uncoloured for the reason `RunStatusBadge` gives: a screen that paints the
 * ordinary case teaches the eye to skip colour, and then the one failure competes with a page
 * of it. `waiting` borrows the amber this app has meant "worth a look, not broken" by since
 * Phase 4 — a document still being embedded is not a problem, it is a reason to come back.
 */
const TONE_CLASS = {
  good: "text-muted-foreground",
  bad: "border-destructive/40 bg-destructive/10 text-destructive",
  waiting: "border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-300",
} as const;

/**
 * Everything an operator does to a base that exists: put documents in it, watch them be
 * read, search it by hand, and remove it.
 *
 * *The documents are polled while any of them is unfinished.* Ingestion is the one thing in
 * this product that happens after the request that started it returns, so a page that showed
 * `pending` and then never changed would be indistinguishable from a broken worker. Polling
 * stops as soon as everything has settled — the list is not live, it is catching up.
 *
 * *The search is the point of the screen, not a nicety.* Without it, "the agent did not use
 * my documents" has two explanations that look identical from outside: nothing matched, or
 * the agent never thought to search. This answers the first one directly, through the same
 * searcher, floor and limit the agent's tool uses.
 */
export function BaseActions({ base }: { base: KnowledgeBase }) {
  const { id, name } = base;
  const router = useRouter();
  const fieldId = useId();
  const { t, locale } = useI18n();
  const { canDelete, canEditTopology } = useCurrentMember();

  const [editing, setEditing] = useState(false);
  const [open, setOpen] = useState(false);
  const [documents, setDocuments] = useState<KnowledgeDocument[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);

  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      setDocuments(await api.listDocuments(id));
      setError(null);
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    }
    // `t` is rebuilt on every render, so it is left out deliberately: including it would
    // make this callback a new function each time and restart the poll timer below on every
    // tick. The language cannot change without the whole tree re-rendering from the layout.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  function toggle() {
    // The first read happens here rather than in an effect: opening the section is an event,
    // and expressing it as one keeps the fetch out of the render cycle — an effect that sets
    // state on its way in is a cascading render, which React now says so explicitly.
    if (!open && documents === null) void load();
    setOpen(!open);
  }

  useEffect(() => {
    // Only while something is actually in flight, and cleared on the way out: a timer left
    // behind by a collapsed section is a page that keeps asking about a base nobody is
    // looking at.
    if (!open || documents === null || !isStillIngesting(documents)) return;
    const timer = setTimeout(() => void load(), POLL_MS);
    return () => clearTimeout(timer);
  }, [open, documents, load]);

  async function send(file: File) {
    // Refused here as well as by the API, which is the same rule said before 20 MiB crosses
    // the network rather than after.
    const refusal = refuseUpload(file);
    if (refusal) {
      setError(describeRefusal(refusal, t, locale));
      return;
    }

    setUploading(file.name);
    setError(null);
    try {
      await api.uploadDocument(id, file);
      setOpen(true);
      await load();
      // The base's document count lives in the server-rendered list above.
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setUploading(null);
      // So the same file can be chosen again after a refusal; an input that still holds it
      // fires no change event.
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function reingest(documentId: string) {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      await api.reingestDocument(id, documentId);
      // The row goes back to `pending`, which is a status the poll above watches — so the
      // list starts following it again without anything else being arranged.
      await load();
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  async function removeDocument(documentId: string) {
    if (pending) return;
    setPending(true);
    try {
      await api.deleteDocument(id, documentId);
      await load();
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  async function removeBase() {
    if (pending) return;
    // Destructive and irreversible — the documents and their vectors go with it. It is also
    // the only way to correct a base registered on the wrong embedding model, which is why
    // the button exists at all. The question in front of it belongs to ConfirmButton.
    setPending(true);
    setError(null);
    try {
      await api.deleteKnowledgeBase(id);
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  async function search(event: FormEvent) {
    event.preventDefault();
    if (searching || !query.trim()) return;

    setSearching(true);
    setSearchError(null);
    try {
      setResult(await api.searchKnowledgeBase(id, query.trim()));
    } catch (thrown) {
      setResult(null);
      setSearchError(describeFailure(failureFrom(thrown), t));
    } finally {
      setSearching(false);
    }
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" onClick={toggle} aria-expanded={open}>
          {open ? t("knowledge.hideDocuments") : t("knowledge.documents")}
        </Button>

        {/* A label wrapping a hidden input, rather than a button that clicks one: the file
            picker only opens from a real user gesture on the input itself. */}
        <Button type="button" size="sm" variant="outline" asChild>
          <label className="cursor-pointer">
            {uploading
              ? t("knowledge.uploading", { filename: uploading })
              : t("knowledge.upload")}
            <input
              ref={fileInput}
              type="file"
              accept={SUPPORTED_EXTENSIONS.join(",")}
              disabled={uploading !== null}
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) void send(file);
              }}
              className="hidden"
            />
          </label>
        </Button>

        {canEditTopology && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setEditing((current) => !current)}
            aria-expanded={editing}
          >
            {editing ? t("common.cancel") : t("common.edit")}
          </Button>
        )}

        {canDelete && (
          <ConfirmButton
            question={t("knowledge.confirmDeleteBase", { name })}
            confirmLabel={t("knowledge.deleteBase")}
            onConfirm={removeBase}
            disabled={pending}
          >
            {t("knowledge.deleteBase")}
          </ConfirmButton>
        )}
      </div>

      {editing && (
        <div className="mt-4">
          <BaseForm initial={base} onDone={() => setEditing(false)} />
        </div>
      )}

      {error && <p className="mt-2 text-sm text-destructive">{error}</p>}

      {open && (
        <>
          <ul className="mt-4 space-y-2">
            {(documents ?? []).map((document) => {
              const described = ingestionOf(document);
              return (
                <li
                  key={document.id}
                  className="flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-sm"
                >
                  <span className="font-mono">{document.filename}</span>
                  <Badge variant="outline" className={`font-normal ${TONE_CLASS[described.tone]}`}>
                    {described.label}
                  </Badge>
                  {document.source_run_id && (
                    <Link
                      href={`/runs/${document.source_run_id}`}
                      className="inline-flex items-center"
                      title={t("knowledge.viewRun")}
                    >
                      <Badge
                        variant="outline"
                        className="cursor-pointer border-emerald-500/40 bg-emerald-500/10 text-[11px] font-medium text-emerald-700 hover:bg-emerald-500/20 dark:text-emerald-300"
                      >
                        {t("knowledge.promotedFromRun", { id: document.source_run_id.slice(0, 8) })}
                      </Badge>
                    </Link>
                  )}
                  <span className="text-xs text-muted-foreground">
                    {describeIngestion(described.detail, t)}
                  </span>
                  <span className="font-mono text-xs tabular-nums text-muted-foreground">
                    {formatBytes(document.size_bytes, locale)}
                  </span>
                  {/* Offered on anything a worker is not already holding: the repair for a
                      failure, and the way to re-read a document whose base changed. */}
                  {described.tone !== "waiting" && (
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="ml-auto"
                      onClick={() => void reingest(document.id)}
                      disabled={pending}
                    >
                      {t("knowledge.reingest")}
                    </Button>
                  )}
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => void removeDocument(document.id)}
                    disabled={pending}
                  >
                    {t("knowledge.removeDocument")}
                  </Button>
                </li>
              );
            })}
          </ul>

          {documents !== null && documents.length === 0 && (
            <p className="mt-4 text-sm text-muted-foreground">
              {t("knowledge.noDocuments", { supported: SUPPORTED_EXTENSIONS.join(", ") })}
            </p>
          )}

          <form onSubmit={search} className="mt-4 flex flex-wrap items-end gap-2">
            <div className="min-w-60 flex-1 space-y-1.5">
              <Label htmlFor={`${fieldId}-query`} className="text-xs text-muted-foreground">
                {t("knowledge.searchLabel")}
              </Label>
              <Input
                id={`${fieldId}-query`}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t("knowledge.searchPlaceholder")}
              />
            </div>
            <Button type="submit" variant="outline" disabled={searching}>
              {searching ? t("knowledge.searching") : t("knowledge.search")}
            </Button>
          </form>

          {searchError && <p className="mt-2 text-sm text-destructive">{searchError}</p>}

          {result && result.hits.length === 0 && (
            <p className="mt-2 text-sm text-muted-foreground">
              {t("knowledge.noHits", { query: result.query })}
            </p>
          )}

          {result && result.hits.length > 0 && (
            <ul className="mt-2 space-y-2">
              {result.hits.map((hit, index) => (
                <li key={`${hit.document}-${index}`} className="rounded-md border px-3 py-2 text-sm">
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    <span className="font-mono">{hit.document}</span>
                    <span className="font-mono tabular-nums">
                      {formatScore(hit.score, locale)}
                    </span>
                    {hit.source_run_id && (
                      <Link
                        href={`/runs/${hit.source_run_id}`}
                        className="ml-auto inline-flex items-center"
                        title={t("knowledge.viewRun")}
                      >
                        <Badge
                          variant="outline"
                          className="cursor-pointer border-emerald-500/40 bg-emerald-500/10 text-[10px] font-medium text-emerald-700 hover:bg-emerald-500/20 dark:text-emerald-300"
                        >
                          {t("knowledge.promotedFromRun", { id: hit.source_run_id.slice(0, 8) })}
                        </Badge>
                      </Link>
                    )}
                  </div>
                  <p className="mt-1 whitespace-pre-wrap text-foreground/80">{hit.excerpt}</p>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
