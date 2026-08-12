import Link from "next/link";

/**
 * The home page, which the `create-next-app` template held until now.
 *
 * It is here because nothing else pointed at the two screens this app is: the template links
 * to Vercel's documentation, so an operator opening the deployment found a starter page and
 * had to be told the URLs. It says what the order is — a tool exists before an agent can be
 * given one — because the API enforces that order and answers 422 to whoever guesses wrong.
 */
export default function Home() {
  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">enxame</h1>
      <p className="mt-2 text-sm text-foreground/60">
        Register what an agent may call, then the agent that calls it.
      </p>

      <div className="mt-8 grid gap-4 sm:grid-cols-2">
        <Link
          href="/tools"
          className="rounded border border-foreground/15 p-4 hover:border-foreground/40"
        >
          <h2 className="font-medium">Tools</h2>
          <p className="mt-1 text-sm text-foreground/60">
            Register an HTTP call, try it in isolation, remove it.
          </p>
        </Link>

        <Link
          href="/agents"
          className="rounded border border-foreground/15 p-4 hover:border-foreground/40"
        >
          <h2 className="font-medium">Agents</h2>
          <p className="mt-1 text-sm text-foreground/60">
            Give an objective and a set of tools, then open one to run it.
          </p>
        </Link>
      </div>
    </main>
  );
}
