"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api } from "@/lib/api";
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
export function BaseForm() {
  const router = useRouter();
  const fieldId = useId();
  const { t } = useI18n();

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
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
      await api.createKnowledgeBase({ name: name.trim(), description: description.trim() });
      setName("");
      setDescription("");
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="rounded border border-foreground/15 p-4">
      <h2 className="font-medium">{t("knowledge.newBase")}</h2>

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

      {error && <p className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</p>}

      <button
        type="submit"
        disabled={pending}
        className="mt-4 rounded bg-foreground px-3 py-1.5 text-sm text-background disabled:opacity-50"
      >
        {pending ? t("common.creating") : t("knowledge.createBase")}
      </button>
    </form>
  );
}
