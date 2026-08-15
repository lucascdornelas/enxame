import Link from "next/link";

import { ApiFailure } from "@/components/api-failure";
import { t } from "@/i18n/dictionaries";
import { formatCostCents } from "@/i18n/format";
import { messages } from "@/i18n/server";
import { api, type Overview } from "@/lib/api";

// The figures change with every run, so a prerendered copy would be wrong before it was shown
// — and the build must not need a running API to compile a page.
export const dynamic = "force-dynamic";

/**
 * The home page, which is now the dashboard (F4.4).
 *
 * It was two cards pointing at two screens, which was the right thing while there was
 * nothing to report. There is now: `runs.cost_cents` has had a writer since Phase 3 and a
 * monthly ceiling since this one, and the question an operator opens the app with — what has
 * this cost me — had no screen that answered it.
 *
 * A month, and one table. The ceiling is monthly (§5.5), so a spend shown beside a cap over
 * any other window is two different numbers in one row; and a table an operator can read at a
 * glance is worth more here than a chart, on a deployment with a handful of agents.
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

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">{say("home.title")}</h1>
      <p className="mt-2 text-sm text-foreground/60">
        {say("home.month", { month: overview.month })}
      </p>

      <dl className="mt-6 grid gap-4 sm:grid-cols-3">
        <div className="rounded border border-foreground/15 p-4">
          <dt className="text-xs text-foreground/60">{say("home.totalRuns")}</dt>
          <dd className="mt-1 font-mono text-xl">{overview.totals.runs}</dd>
        </div>
        <div className="rounded border border-foreground/15 p-4">
          <dt className="text-xs text-foreground/60">{say("home.totalCost")}</dt>
          <dd className="mt-1 font-mono text-xl">
            {formatCostCents(overview.totals.cost_cents, locale)}
          </dd>
        </div>
        <div className="rounded border border-foreground/15 p-4">
          <dt className="text-xs text-foreground/60">{say("home.totalTokens")}</dt>
          <dd className="mt-1 font-mono text-xl">
            {overview.totals.input_tokens + overview.totals.output_tokens}
          </dd>
        </div>
      </dl>

      {overview.agents.length === 0 ? (
        <p className="mt-8 text-sm text-foreground/60">{say("home.empty")}</p>
      ) : (
        // The table scrolls inside itself rather than making the page scroll sideways: a
        // deployment with long agent names should not push the navigation off the screen.
        <div className="mt-8 overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-foreground/15 text-left text-xs text-foreground/60">
                <th className="py-2 pr-4 font-normal">{say("agents.one")}</th>
                <th className="py-2 pr-4 text-right font-normal">{say("home.runs")}</th>
                <th className="py-2 pr-4 text-right font-normal">{say("home.failed")}</th>
                <th className="py-2 pr-4 text-right font-normal">{say("home.tokens")}</th>
                <th className="py-2 text-right font-normal">{say("home.cost")}</th>
              </tr>
            </thead>
            <tbody>
              {overview.agents.map((agent) => {
                const ceiling = cap(agent);
                // Amber at four fifths, which is where the API's own warning fires: the
                // screen and the log agree about when a month is worth looking at.
                const near = ceiling !== null && ceiling > 0 && spent(agent) >= ceiling * 0.8;
                return (
                  <tr key={agent.id} className="border-b border-foreground/10">
                    <td className="py-2 pr-4">
                      <Link
                        href={`/agents/${agent.id}`}
                        className="underline underline-offset-4"
                      >
                        {agent.name}
                      </Link>
                      {agent.status !== "active" && (
                        <span className="ml-2 rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300">
                          {agent.status}
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-4 text-right font-mono">
                      {Object.values(agent.runs).reduce((total, count) => total + count, 0)}
                    </td>
                    <td className="py-2 pr-4 text-right font-mono text-foreground/60">
                      {agent.runs.failed ?? 0}
                    </td>
                    <td className="py-2 pr-4 text-right font-mono text-foreground/60">
                      {agent.input_tokens + agent.output_tokens}
                    </td>
                    <td
                      className={`py-2 text-right font-mono ${
                        near ? "text-amber-700 dark:text-amber-300" : ""
                      }`}
                    >
                      {formatCostCents(agent.cost_cents, locale)}
                      {ceiling !== null && (
                        <span className="text-foreground/50">
                          {" / "}
                          {formatCostCents(agent.monthly_cap_cents!, locale)}
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <p className="mt-6 text-xs text-foreground/50">{say("home.costNote")}</p>
    </main>
  );
}
