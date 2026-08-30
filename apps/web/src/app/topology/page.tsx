import { ApiFailure } from "@/components/api-failure";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type Topology } from "@/lib/api";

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
      <h1 className="text-2xl font-semibold tracking-tight">{say("nav.topology")}</h1>
      <p className="mt-1 mb-8 text-sm text-muted-foreground">{say("topology.intro")}</p>
      <TopologyGraph topology={topology} />
    </main>
  );
}
