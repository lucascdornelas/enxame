import { ApiFailure } from "@/components/api-failure";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type EmbeddingCatalogue, type KnowledgeBase } from "@/lib/api";

import { BaseActions } from "./base-actions";
import { BaseForm } from "./base-form";

// The list changes whenever this page's own form is used, and a document's status changes
// while nobody is looking — so a prerendered copy would be wrong before it was shown.
export const dynamic = "force-dynamic";

export default async function KnowledgeBasesPage() {
  const { dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1], values?: Parameters<typeof t>[2]) =>
    t(dictionary, key, values);

  let bases: KnowledgeBase[];
  let embedding: EmbeddingCatalogue;
  try {
    // In parallel: the list is the screen and the catalogue is what the form offers. Fetched
    // here rather than in the client component because it is a plain read a server component
    // can make before the page is sent — an effect would render a select with nothing in it
    // first, which an operator can reach and change before it knows the choices.
    [bases, embedding] = await Promise.all([
      api.listKnowledgeBases(),
      api.listEmbeddingProviders(),
    ]);
  } catch (thrown) {
    // The form is left off deliberately, as on every other screen: a page that cannot list
    // cannot show what a create did, and offering one is offering to lose what was typed.
    return <ApiFailure title={say("knowledge.title")} error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">{say("knowledge.title")}</h1>
      <p className="mt-2 mb-6 text-sm text-foreground/60">{say("knowledge.intro")}</p>

      <BaseForm embedding={embedding} />

      <ul className="mt-8 space-y-3">
        {bases.map((base) => (
          <li key={base.id} className="rounded border border-foreground/15 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{base.name}</span>
              <span className="text-xs text-foreground/60">
                {say("knowledge.documentCount", { count: base.document_count })}
              </span>
              {/* Shown, not hidden behind a details toggle: it is the one decision about a
                  base that cannot be changed. Every vector was computed by this model, and
                  scores from two models are not comparable — so correcting it means deleting
                  the base and uploading everything again. */}
              <span
                className="rounded bg-foreground/10 px-2 py-0.5 font-mono text-xs"
                title={say("knowledge.embeddingModelHint")}
              >
                {base.embedding_provider}/{base.embedding_model}
              </span>
            </div>

            <p className="mt-2 text-sm text-foreground/70">{base.description}</p>

            <BaseActions base={base} />
          </li>
        ))}
      </ul>

      {bases.length === 0 && (
        <p className="mt-8 text-sm text-foreground/60">{say("knowledge.empty")}</p>
      )}
    </main>
  );
}
