import { ApiFailure } from "@/components/api-failure";
import { api, type KnowledgeBase } from "@/lib/api";

import { BaseActions } from "./base-actions";
import { BaseForm } from "./base-form";

// The list changes whenever this page's own form is used, and a document's status changes
// while nobody is looking — so a prerendered copy would be wrong before it was shown.
export const dynamic = "force-dynamic";

export default async function KnowledgeBasesPage() {
  let bases: KnowledgeBase[];
  try {
    bases = await api.listKnowledgeBases();
  } catch (thrown) {
    // The form is left off deliberately, as on every other screen: a page that cannot list
    // cannot show what a create did, and offering one is offering to lose what was typed.
    return <ApiFailure title="Knowledge bases" error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">Knowledge bases</h1>
      <p className="mt-2 mb-6 text-sm text-foreground/60">
        A base is a set of documents an agent may search. Its description is not
        documentation: the model reads it when deciding whether to search at all.
      </p>

      <BaseForm />

      <ul className="mt-8 space-y-3">
        {bases.map((base) => (
          <li key={base.id} className="rounded border border-foreground/15 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{base.name}</span>
              <span className="text-xs text-foreground/60">
                {base.document_count} {base.document_count === 1 ? "document" : "documents"}
              </span>
              {/* Shown, not hidden behind a details toggle: it is the one decision about a
                  base that cannot be changed. Every vector was computed by this model, and
                  scores from two models are not comparable — so correcting it means deleting
                  the base and uploading everything again. */}
              <span
                className="rounded bg-foreground/10 px-2 py-0.5 font-mono text-xs"
                title="Every vector in this base was computed by this model. Changing it would mean reprocessing every document, so there is no way to change it."
              >
                {base.embedding_provider}/{base.embedding_model}
              </span>
            </div>

            <p className="mt-2 text-sm text-foreground/70">{base.description}</p>

            <BaseActions id={base.id} name={base.name} />
          </li>
        ))}
      </ul>

      {bases.length === 0 && (
        <p className="mt-8 text-sm text-foreground/60">
          No bases yet. An agent with no base is never offered the search tool at all.
        </p>
      )}
    </main>
  );
}
