import { SparklesIcon } from "lucide-react";
import Link from "next/link";

import { ApiFailure } from "@/components/api-failure";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type Topology } from "@/lib/api";

import { ExportBlueprintButton } from "./export-blueprint-button";
import { ImportBlueprintDialog } from "./import-blueprint-dialog";
import { TopologyGraph } from "./topology-graph";

// The graph reflects whatever is registered at the moment the page loads (spec: no live
// update in this phase), and the build must not need a running API to compile a page.
export const dynamic = "force-dynamic";

export default async function TopologyPage() {
  const { dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1]) => t(dictionary, key);

  let topology: Topology;
  try {
    topology = await api.topology();
  } catch (thrown) {
    return <ApiFailure title={say("nav.topology")} error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{say("nav.topology")}</h1>
          <p className="mt-1 text-sm text-muted-foreground">{say("topology.intro")}</p>
        </div>
        <div className="flex items-center gap-2">
          <Button asChild variant="default" size="sm">
            <Link href="/architect">
              <SparklesIcon className="size-4 mr-1.5" />
              {say("topology.designWithAi")}
            </Link>
          </Button>
          <ImportBlueprintDialog />
          <ExportBlueprintButton />
        </div>
      </div>
      <div className="mt-8">
        <TopologyGraph topology={topology} />
      </div>
    </main>
  );
}
