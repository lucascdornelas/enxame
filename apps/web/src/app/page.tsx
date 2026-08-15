import Link from "next/link";

import { ApiFailure } from "@/components/api-failure";
import { RunStrip } from "@/components/run-strip";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { t } from "@/i18n/dictionaries";
import { formatCostCents } from "@/i18n/format";
import { messages } from "@/i18n/server";
import { api, type Overview } from "@/lib/api";

// The figures change with every run, so a prerendered copy would be wrong before it was shown
// — and the build must not need a running API to compile a page.
export const dynamic = "force-dynamic";

/**
 * The home page, which is the dashboard (F4.4).
 *
 * It was two cards pointing at two screens, which was the right thing while there was
 * nothing to report. There is now: `runs.cost_cents` has had a writer since Phase 3 and a
 * monthly ceiling since Phase 4, and the question an operator opens the app with — what has
 * this cost me — had no screen that answered it.
 *
 * A month, and one table. The ceiling is monthly (§5.5), so a spend shown beside a cap over
 * any other window is two different numbers in one row; and a table an operator can read at a
 * glance is worth more here than a chart, on a deployment with a handful of agents.
 *
 * **Every figure on this screen is monospaced with tabular figures**, which is the one
 * typographic rule the redesign runs on: these columns are read down, not across, and
 * proportional digits make 1,024 and 9,984 different lengths. Prose keeps the sans face.
 */
export default async function Home(props: PageProps<"/">) {
  const month = (await props.searchParams).month;
  const { locale, dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1], values?: Parameters<typeof t>[2]) =>
    t(dictionary, key, values);

  let overview: Overview;
  try {
    overview = await api.overview(typeof month === "string" ? month : undefined);
  } catch (thrown) {
    return <ApiFailure title={say("home.title")} error={thrown} />;
  }

  const spent = (agent: Overview["agents"][number]) => Number(agent.cost_cents);
  const cap = (agent: Overview["agents"][number]) =>
    agent.monthly_cap_cents === null ? null : Number(agent.monthly_cap_cents);

  const totals: { label: Parameters<typeof t>[1]; value: string }[] = [
    { label: "home.totalRuns", value: String(overview.totals.runs) },
    { label: "home.totalCost", value: formatCostCents(overview.totals.cost_cents, locale) },
    {
      label: "home.totalTokens",
      value: String(overview.totals.input_tokens + overview.totals.output_tokens),
    },
  ];

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">{say("home.title")}</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        {say("home.month", { month: overview.month })}
      </p>

      <div className="mt-8 grid gap-4 sm:grid-cols-3">
        {totals.map((total) => (
          <Card key={total.label}>
            <CardHeader className="pb-2">
              <CardDescription className="text-xs">{say(total.label)}</CardDescription>
              <CardTitle className="font-mono text-2xl tabular-nums">{total.value}</CardTitle>
            </CardHeader>
          </Card>
        ))}
      </div>

      {overview.agents.length === 0 ? (
        <Card className="mt-8">
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {say("home.empty")}
          </CardContent>
        </Card>
      ) : (
        <Card className="mt-8 overflow-hidden">
          {/* The table scrolls inside itself rather than making the page scroll sideways: a
              deployment with long agent names should not push the navigation off the screen. */}
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{say("agents.one")}</TableHead>
                  <TableHead className="w-40">{say("home.outcomes")}</TableHead>
                  <TableHead className="text-right">{say("home.runs")}</TableHead>
                  <TableHead className="text-right">{say("home.tokens")}</TableHead>
                  <TableHead className="text-right">{say("home.cost")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {overview.agents.map((agent) => {
                  const ceiling = cap(agent);
                  // Amber at four fifths, which is where the API's own warning fires: the
                  // screen and the log agree about when a month is worth looking at.
                  const near = ceiling !== null && ceiling > 0 && spent(agent) >= ceiling * 0.8;
                  const runs = Object.values(agent.runs).reduce(
                    (sum, count) => sum + count,
                    0,
                  );
                  return (
                    <TableRow key={agent.id}>
                      <TableCell className="font-medium">
                        <Link
                          href={`/agents/${agent.id}`}
                          className="underline-offset-4 hover:underline"
                        >
                          {agent.name}
                        </Link>
                        {agent.status !== "active" && (
                          // The run route refuses anything that is not active, so a paused
                          // agent rejects every trigger. Reading that on the run rather than
                          // here would send the operator looking for a fault in the worker.
                          <Badge variant="secondary" className="ml-2 font-normal">
                            {agent.status}
                          </Badge>
                        )}
                      </TableCell>
                      <TableCell>
                        <RunStrip runs={agent.runs} dictionary={dictionary} />
                      </TableCell>
                      <TableCell className="text-right font-mono tabular-nums">{runs}</TableCell>
                      <TableCell className="text-right font-mono tabular-nums text-muted-foreground">
                        {agent.input_tokens + agent.output_tokens}
                      </TableCell>
                      <TableCell
                        className={`text-right font-mono tabular-nums ${
                          near ? "text-amber-600 dark:text-amber-400" : ""
                        }`}
                      >
                        {formatCostCents(agent.cost_cents, locale)}
                        {ceiling !== null && (
                          <span className="text-muted-foreground">
                            {" / "}
                            {formatCostCents(agent.monthly_cap_cents!, locale)}
                          </span>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        </Card>
      )}

      <p className="mt-4 text-xs text-muted-foreground">{say("home.costNote")}</p>
    </main>
  );
}
