"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";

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

import { BaseForm } from "./base-form";

/** How often to look again while a document is still being worked on. */
const POLL_MS = 2000;

const TONE_CLASS = {
  good: "bg-foreground/5 text-foreground/60",
  bad: "bg-red-500/20 text-red-700 dark:text-red-300",
  waiting: "bg-amber-500/20 text-amber-700 dark:text-amber-300",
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
    // Destructive and irreversible — the documents and their vectors go with it — so it asks
    // first. It is also the only way to correct a base registered on the wrong embedding
    // model, which is why the button exists at all.
    if (!window.confirm(t("knowledge.confirmDeleteBase", { name }))) return;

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
    <div className="mt-3">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <button
          type="button"
          onClick={toggle}
          className="text-foreground/70 hover:text-foreground"
        >
          {open ? t("knowledge.hideDocuments") : t("knowledge.documents")}
        </button>

        <label className="cursor-pointer text-foreground/70 hover:text-foreground">
          {uploading ? t("knowledge.uploading", { filename: uploading }) : t("knowledge.upload")}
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

        <button
          type="button"
          onClick={() => setEditing((current) => !current)}
          className="text-foreground/70 hover:text-foreground"
          aria-expanded={editing}
        >
          {editing ? t("common.cancel") : t("common.edit")}
        </button>

        <button
          type="button"
          onClick={() => void removeBase()}
          disabled={pending}
          className="text-red-600 hover:underline disabled:opacity-50 dark:text-red-400"
        >
          {t("knowledge.deleteBase")}
        </button>
      </div>

      {editing && (
        <div className="mt-3">
          <BaseForm initial={base} onDone={() => setEditing(false)} />
        </div>
      )}

      {error && <p className="mt-2 text-sm text-red-600 dark:text-red-400">{error}</p>}

      {open && (
        <>
          <ul className="mt-3 space-y-2">
            {(documents ?? []).map((document) => {
              const described = ingestionOf(document);
              return (
                <li
                  key={document.id}
                  className="flex flex-wrap items-center gap-2 rounded border border-foreground/10 px-3 py-2 text-sm"
                >
                  <span className="font-mono">{document.filename}</span>
                  <span className={`rounded px-2 py-0.5 text-xs ${TONE_CLASS[described.tone]}`}>
                    {described.label}
                  </span>
                  <span className="text-xs text-foreground/60">
                    {describeIngestion(described.detail, t)}
                  </span>
                  <span className="text-xs text-foreground/40">
                    {formatBytes(document.size_bytes, locale)}
                  </span>
                  {/* Offered on anything a worker is not already holding: the repair for a
                      failure, and the way to re-read a document whose base changed. */}
                  {described.tone !== "waiting" && (
                    <button
                      type="button"
                      onClick={() => void reingest(document.id)}
                      disabled={pending}
                      className="ml-auto text-xs text-foreground/50 hover:text-foreground disabled:opacity-50"
                    >
                      {t("knowledge.reingest")}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => void removeDocument(document.id)}
                    disabled={pending}
                    className="text-xs text-foreground/50 hover:text-red-600 disabled:opacity-50"
                  >
                    {t("knowledge.removeDocument")}
                  </button>
                </li>
              );
            })}
          </ul>

          {documents !== null && documents.length === 0 && (
            <p className="mt-3 text-sm text-foreground/60">
              {t("knowledge.noDocuments", { supported: SUPPORTED_EXTENSIONS.join(", ") })}
            </p>
          )}

          <form onSubmit={search} className="mt-4 flex flex-wrap items-end gap-2">
            <div className="min-w-60 flex-1">
              <label htmlFor={`${fieldId}-query`} className="block text-xs text-foreground/60">
                {t("knowledge.searchLabel")}
              </label>
              <input
                id={`${fieldId}-query`}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                className="mt-1 w-full rounded border border-foreground/20 bg-transparent px-2 py-1 text-sm"
                placeholder={t("knowledge.searchPlaceholder")}
              />
            </div>
            <button
              type="submit"
              disabled={searching}
              className="rounded border border-foreground/20 px-3 py-1.5 text-sm disabled:opacity-50"
            >
              {searching ? t("knowledge.searching") : t("knowledge.search")}
            </button>
          </form>

          {searchError && (
            <p className="mt-2 text-sm text-red-600 dark:text-red-400">{searchError}</p>
          )}

          {result && result.hits.length === 0 && (
            <p className="mt-2 text-sm text-foreground/60">
              {t("knowledge.noHits", { query: result.query })}
            </p>
          )}

          {result && result.hits.length > 0 && (
            <ul className="mt-2 space-y-2">
              {result.hits.map((hit, index) => (
                <li
                  key={`${hit.document}-${index}`}
                  className="rounded border border-foreground/10 px-3 py-2 text-sm"
                >
                  <div className="flex items-center gap-2 text-xs text-foreground/60">
                    <span className="font-mono">{hit.document}</span>
                    <span>{formatScore(hit.score, locale)}</span>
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
