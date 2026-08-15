"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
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
    <Card>
      <CardContent>
        <form onSubmit={submit} className="space-y-4">
          <div>
            <h2 className="font-medium">
              {editing ? t("knowledge.editBase") : t("knowledge.newBase")}
            </h2>
            {editing && (
              <p className="mt-1 text-xs text-muted-foreground">
                {t("knowledge.embeddingFixed")}
              </p>
            )}
          </div>

          <div className="grid gap-4 sm:grid-cols-[1fr_2fr]">
            <div className="space-y-1.5">
              <Label htmlFor={`${fieldId}-name`}>{t("field.name")}</Label>
              <Input
                id={`${fieldId}-name`}
                value={name}
                onChange={(event) => setName(event.target.value)}
                required
                placeholder={t("knowledge.namePlaceholder")}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`${fieldId}-description`}>{t("field.description")}</Label>
              <Input
                id={`${fieldId}-description`}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                required
                placeholder={t("knowledge.descriptionPlaceholder")}
              />
              <p className="text-xs text-muted-foreground">{t("knowledge.descriptionHint")}</p>
            </div>
          </div>

          {embedding && !editing && (
            <div className="space-y-1.5">
              <Label htmlFor={`${fieldId}-model`}>{t("knowledge.embeddingModel")}</Label>
              <Select value={model} onValueChange={setModel}>
                <SelectTrigger id={`${fieldId}-model`} className="w-full font-mono text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {embedding.items.map((provider) =>
                    provider.models.map((entry) => (
                      <SelectItem
                        key={`${provider.name}/${entry.name}`}
                        value={`${provider.name}/${entry.name}`}
                        className="font-mono text-xs"
                        // Disabled rather than absent, like the chat providers: an operator
                        // who cannot find OpenAI in a shorter list has nowhere to read why.
                        disabled={!provider.configured}
                      >
                        {provider.name}/{entry.name} · {entry.dimensions}d
                        {provider.configured ? "" : ` — ${provider.key_env_var}`}
                      </SelectItem>
                    )),
                  )}
                </SelectContent>
              </Select>
              {/* The warning belongs here, where the decision is made, rather than only on
                  the list where it can be read afterwards. */}
              <p className="text-xs text-amber-700 dark:text-amber-300">
                {t("knowledge.embeddingPermanent")}
              </p>
            </div>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          <Button type="submit" disabled={pending}>
            {pending
              ? editing
                ? t("common.saving")
                : t("common.creating")
              : editing
                ? t("common.save")
                : t("knowledge.createBase")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
