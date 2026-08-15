import { ApiFailure } from "@/components/api-failure";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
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
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">{say("knowledge.title")}</h1>
      <p className="mt-1 mb-8 text-sm text-muted-foreground">{say("knowledge.intro")}</p>

      <BaseForm embedding={embedding} />

      <ul className="mt-8 space-y-4">
        {bases.map((base) => (
          <li key={base.id}>
            <Card>
              <CardHeader className="gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{base.name}</span>
                  <span className="font-mono text-xs tabular-nums text-muted-foreground">
                    {say("knowledge.documentCount", { count: base.document_count })}
                  </span>
                  {/* Shown, not hidden behind a toggle: it is the one decision about a base
                      that cannot be changed. Every vector was computed by this model, and
                      scores from two models are not comparable — so correcting it means
                      deleting the base and uploading everything again. */}
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Badge variant="outline" className="ml-auto font-mono font-normal">
                        {base.embedding_provider}/{base.embedding_model}
                      </Badge>
                    </TooltipTrigger>
                    <TooltipContent className="max-w-xs">
                      {say("knowledge.embeddingModelHint")}
                    </TooltipContent>
                  </Tooltip>
                </div>
                <p className="text-sm text-muted-foreground">{base.description}</p>
              </CardHeader>

              <CardContent>
                <BaseActions base={base} />
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>

      {bases.length === 0 && (
        <Card className="mt-8">
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {say("knowledge.empty")}
          </CardContent>
        </Card>
      )}
    </main>
  );
}
