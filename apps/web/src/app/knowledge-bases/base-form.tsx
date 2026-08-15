"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type EmbeddingCatalogue, type KnowledgeBase } from "@/lib/api";
import { failureFrom } from "@/lib/forms";

/**
 * Register a knowledge base.
 *
 * Two fields, and the absence of a third is the decision. The embedding model is **not**
 * offered: this deployment's default is used, because the choice is irreversible per base
 * (§4.5) and a select on a create form is where an irreversible choice is made least
 * carefully. A deployment that wants another model sets `DEFAULT_EMBEDDING_MODEL`; the
 * model each base ended up on is shown in the list beside it.
 *
 * The consequence is stated rather than hidden: bases attached to one agent must share an
 * embedding model, and with one default they always do.
 */
export function BaseForm({
  embedding,
  initial,
  onDone,
}: {
  /** What this deployment can embed with. Absent on the edit form, which cannot change it. */
  embedding?: EmbeddingCatalogue;
  initial?: KnowledgeBase;
  onDone?: () => void;
}) {
  const router = useRouter();
  const fieldId = useId();
  const { t } = useI18n();

  const editing = initial !== undefined;
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  // One box for the pair, because they are one choice: a model belongs to exactly one
  // provider, and two selects would let an operator hold a combination that does not exist
  // and find out on submit.
  const [model, setModel] = useState(
    embedding ? `${embedding.default_provider}/${embedding.default_model}` : "",
  );
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    // The same guard the button's `disabled` gives, from the other side: for the Enter key
    // and for a click landing in the same tick as the one that started the request.
    if (pending) return;

    setPending(true);
    setError(null);
    try {
      const [chosenProvider, ...rest] = model.split("/");
      const body = {
        name: name.trim(),
        description: description.trim(),
        // Sent only on a create: the model is fixed for the life of a base, and the API
        // refuses it by name on an edit. Omitted entirely when the form had no catalogue to
        // offer, which leaves the deployment's default in charge.
        ...(embedding && !editing
          ? { embedding_provider: chosenProvider, embedding_model: rest.join("/") }
          : {}),
      };
      if (initial) {
        // Name and description only. The embedding model is fixed for the life of the base —
        // every vector in it was computed by that model, and scores from two models are not
        // comparable — and the API refuses it by name rather than ignoring it.
        await api.patchKnowledgeBase(initial.id, body);
        onDone?.();
      } else {
        await api.createKnowledgeBase(body);
        setName("");
        setDescription("");
      }
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="rounded border border-foreground/15 p-4">
      <h2 className="font-medium">
        {editing ? t("knowledge.editBase") : t("knowledge.newBase")}
      </h2>
      {editing && (
        <p className="mt-1 text-xs text-foreground/50">{t("knowledge.embeddingFixed")}</p>
      )}

      <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_2fr]">
        <div>
          <label htmlFor={`${fieldId}-name`} className="block text-sm">
            {t("field.name")}
          </label>
          <input
            id={`${fieldId}-name`}
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
            className="mt-1 w-full rounded border border-foreground/20 bg-transparent px-2 py-1 text-sm"
            placeholder={t("knowledge.namePlaceholder")}
          />
        </div>

        <div>
          <label htmlFor={`${fieldId}-description`} className="block text-sm">
            {t("field.description")}
          </label>
          <input
            id={`${fieldId}-description`}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            required
            className="mt-1 w-full rounded border border-foreground/20 bg-transparent px-2 py-1 text-sm"
            placeholder={t("knowledge.descriptionPlaceholder")}
          />
          <p className="mt-1 text-xs text-foreground/60">{t("knowledge.descriptionHint")}</p>
        </div>
      </div>

      {embedding && !editing && (
        <div className="mt-3">
          <label htmlFor={`${fieldId}-model`} className="block text-sm">
            {t("knowledge.embeddingModel")}
          </label>
          <select
            id={`${fieldId}-model`}
            value={model}
            onChange={(event) => setModel(event.target.value)}
            className="mt-1 w-full rounded border border-foreground/20 bg-transparent px-2 py-1 font-mono text-xs"
          >
            {embedding.items.map((provider) =>
              provider.models.map((entry) => (
                <option
                  key={`${provider.name}/${entry.name}`}
                  value={`${provider.name}/${entry.name}`}
                  // Disabled rather than absent, like the chat providers: an operator who
                  // cannot find OpenAI in a shorter list has nowhere to read why.
                  disabled={!provider.configured}
                >
                  {provider.name}/{entry.name} · {entry.dimensions}d
                  {provider.configured ? "" : ` — ${provider.key_env_var}`}
                </option>
              )),
            )}
          </select>
          {/* The warning belongs here, where the decision is made, rather than only on the
              list where it can be read afterwards. */}
          <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
            {t("knowledge.embeddingPermanent")}
          </p>
        </div>
      )}

      {error && <p className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</p>}

      <button
        type="submit"
        disabled={pending}
        className="mt-4 rounded bg-foreground px-3 py-1.5 text-sm text-background disabled:opacity-50"
      >
        {pending
          ? editing
            ? t("common.saving")
            : t("common.creating")
          : editing
            ? t("common.save")
            : t("knowledge.createBase")}
      </button>
    </form>
  );
}
