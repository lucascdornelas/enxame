"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { api } from "@/lib/api";
import { describeFailure, failureFrom } from "@/lib/forms";

/**
 * Register an agent.
 *
 * Through `api.createAgent` for the same reason the tool form goes through the client: the
 * two refusals this form earns — 409 for a name already taken, 422 naming a `tool_id` that
 * is not registered — are sentences the API already wrote, and a hand-rolled `fetch` would
 * show them as the JSON they arrived in.
 */
export function AgentForm({ tools }: { tools: { id: string; name: string }[] }) {
  const router = useRouter();
  const fieldId = useId();

  const [name, setName] = useState("");
  const [objective, setObjective] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  function toggle(id: string) {
    setSelected((current) =>
      current.includes(id) ? current.filter((other) => other !== id) : [...current, id],
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    // Same guard as the tool form: without it a second click creates a second agent, or
    // earns a 409 for a name that was submitted once.
    if (pending) return;

    setPending(true);
    setError(null);
    try {
      // Trimmed here rather than in a helper: `name` and `objective` are only checked for
      // being non-empty, so a pasted trailing newline is accepted and then reappears in the
      // system prompt.
      await api.createAgent({
        name: name.trim(),
        objective: objective.trim(),
        tool_ids: selected,
      });
      setName("");
      setObjective("");
      setSelected([]);
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown)));
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded border border-foreground/15 p-4">
      <div>
        <label htmlFor={`${fieldId}-name`} className="block text-sm font-medium">
          Name
        </label>
        <input
          id={`${fieldId}-name`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={name}
          onChange={(event) => setName(event.target.value)}
          required
        />
      </div>

      <div>
        <label htmlFor={`${fieldId}-objective`} className="block text-sm font-medium">
          Objective
        </label>
        <p className="text-xs text-foreground/60">
          This becomes the system prompt. Say what the agent is for and how to finish.
        </p>
        <textarea
          id={`${fieldId}-objective`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={objective}
          onChange={(event) => setObjective(event.target.value)}
          rows={4}
          required
        />
      </div>

      <fieldset className="space-y-1">
        <legend className="text-sm font-medium">Tools</legend>
        {tools.length === 0 && (
          <p className="text-xs text-foreground/60">
            No tools registered. The agent will be able to answer, but not to call anything.
          </p>
        )}
        {tools.map((tool) => (
          <label key={tool.id} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={selected.includes(tool.id)}
              onChange={() => toggle(tool.id)}
            />
            <span className="font-mono">{tool.name}</span>
          </label>
        ))}
      </fieldset>

      <p className="text-xs text-foreground/60">
        Provider, model and iteration limit take the API&apos;s defaults in this phase.
      </p>

      {error && (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {error}
        </p>
      )}

      <button
        type="submit"
        disabled={pending}
        className="rounded bg-foreground px-4 py-2 text-background disabled:opacity-50"
      >
        {pending ? "Creating…" : "Create agent"}
      </button>
    </form>
  );
}
