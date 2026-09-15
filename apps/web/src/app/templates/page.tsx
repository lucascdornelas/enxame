import { ApiFailure } from "@/components/api-failure";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type TemplateSummary } from "@/lib/api";
import { TemplatesGallery } from "./templates-gallery";

export const dynamic = "force-dynamic";

export default async function TemplatesPage() {
  const { dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1]) => t(dictionary, key);

  let templates: TemplateSummary[];
  try {
    templates = await api.listTemplates();
  } catch (thrown) {
    return <ApiFailure title={say("templates.title")} error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-6xl px-6 py-10">
      <div className="mb-8 space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">
          {say("templates.title")}
        </h1>
        <p className="text-sm text-muted-foreground">
          {say("templates.subtitle")}
        </p>
      </div>

      <TemplatesGallery initialTemplates={templates} />
    </main>
  );
}
