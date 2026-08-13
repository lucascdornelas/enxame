import { ApiFailure } from "@/components/api-failure";
import { api, type Tool } from "@/lib/api";

import { ToolActions } from "./tool-actions";
import { ToolForm } from "./tool-form";

// The catalogue changes whenever this page's own form is used, so a prerendered copy would
// be wrong before it was shown. It also keeps the build from calling an API that need not be
// running to compile the app.
export const dynamic = "force-dynamic";

export default async function ToolsPage() {
  let tools: Tool[];
  try {
    tools = await api.listTools();
  } catch (thrown) {
    // The form is left off deliberately: a screen that cannot list is a screen that cannot
    // show what a create did, and offering one is offering to lose what was typed into it.
    return <ApiFailure title="Tools" error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">Tools</h1>
      <p className="mt-2 mb-6 text-sm text-foreground/60">
        A tool is one HTTP call an agent may make. The description is not documentation: the
        model reads it to decide whether to call this tool at all.
      </p>

      <ToolForm />

      <ul className="mt-8 space-y-3">
        {tools.map((tool) => (
          <li key={tool.id} className="rounded border border-foreground/15 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-foreground/10 px-2 py-0.5 text-xs">{tool.kind}</span>
              <span className="font-mono font-medium">{tool.name}</span>
              {tool.enabled ? (
                <span className="rounded bg-foreground/5 px-2 py-0.5 text-xs text-foreground/60">
                  enabled
                </span>
              ) : (
                // Loud on purpose, and never absent: a disabled tool is dropped before it can
                // be bound to any agent's model, so an agent that lists it silently cannot
                // call it. Two rows that look identical is how that becomes unexplainable.
                <span
                  className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300"
                  title="Disabled tools are dropped before an agent's model is bound, so no run can call this."
                >
                  disabled
                </span>
              )}
            </div>

            <p className="mt-2 text-sm text-foreground/70">{tool.description}</p>

            <details className="mt-3">
              <summary className="cursor-pointer text-xs text-foreground/60">
                Registration
              </summary>
              <div className="mt-2 grid gap-3 sm:grid-cols-2">
                <div>
                  <p className="text-xs text-foreground/60">input_schema</p>
                  <pre className="mt-1 overflow-x-auto rounded bg-foreground/5 p-2 font-mono text-xs">
                    {JSON.stringify(tool.input_schema, null, 2)}
                  </pre>
                </div>
                <div>
                  <p className="text-xs text-foreground/60">config</p>
                  <pre className="mt-1 overflow-x-auto rounded bg-foreground/5 p-2 font-mono text-xs">
                    {JSON.stringify(tool.config, null, 2)}
                  </pre>
                </div>
              </div>
            </details>

            <ToolActions
              id={tool.id}
              kind={tool.kind}
              name={tool.name}
              inputSchema={tool.input_schema}
            />
          </li>
        ))}
      </ul>

      {tools.length === 0 && (
        <p className="mt-8 text-sm text-foreground/60">
          No tools registered yet. An agent with no tools can still run — it just has nothing
          to call.
        </p>
      )}
    </main>
  );
}
