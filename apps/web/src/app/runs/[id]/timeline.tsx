"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { isRunFinished, type RunStep } from "@/lib/api";
import { mergeStep, parseStep, stepBody, stepLabel } from "@/lib/runs";

/** What the connection is doing, which is not the same question as what the run is doing. */
type Connection = "live" | "reconnecting" | "closed";

/**
 * One run as it happens: the stored history, then whatever the stream adds to it.
 *
 * The `EventSource` is left to reconnect by itself, and that is the whole of the error
 * handling. The draft closed the stream on the first error — which turns a dropped Wi-Fi
 * packet into a timeline that never updates again, and throws away the one mechanism that
 * would have recovered it: the browser reconnects on its own, sends back the last frame's
 * `id`, and the API resumes from there. What is left to do here is say which of the two
 * error states the stream is in, because they are not the same news. A browser that stops
 * reconnecting has been refused (a 404, or a body that is not an event stream), and nothing
 * further will arrive without a reload.
 */
export function Timeline({
  runId,
  initialSteps,
  initialStatus,
}: {
  runId: string;
  initialSteps: RunStep[];
  initialStatus: string;
}) {
  const router = useRouter();
  const [steps, setSteps] = useState<RunStep[]>(initialSteps);
  const [status, setStatus] = useState(initialStatus);
  const [connection, setConnection] = useState<Connection>("live");

  // Decided once, at mount, and deliberately not re-derived from the prop. The effect below
  // depends on what it reads, so reading `initialStatus` there would tear down the
  // `EventSource` and build a new one every time a re-render carried a new value — losing
  // the frames in between and replaying the history to no purpose. A run that was finished
  // when this page was rendered never becomes live again, so there is nothing to re-decide.
  const [follow] = useState(() => !isRunFinished(initialStatus));

  useEffect(() => {
    if (!follow) return;

    const source = new EventSource(`/api/stream/${runId}`);

    source.addEventListener("step", (event) => {
      // A frame that will not parse is dropped rather than thrown: an exception raised in
      // here reaches nothing that can report it, and the rest of the run still arrives.
      const step = parseStep((event as MessageEvent).data);
      if (step) setSteps((current) => mergeStep(current, step));
    });
    source.addEventListener("status", (event) => {
      setStatus((JSON.parse((event as MessageEvent).data) as { status: string }).status);
    });
    source.addEventListener("done", (event) => {
      setStatus((JSON.parse((event as MessageEvent).data) as { status: string }).status);
      source.close();
      setConnection("closed");
      // The run's output and its error are on the page around this component, rendered by
      // the server when the run had neither. This is the moment they exist.
      router.refresh();
    });

    source.onopen = () => setConnection("live");
    source.onerror = () => {
      // `CLOSED` means the browser has given up — it does not retry a refusal, only a
      // dropped connection. Anything else is a retry already under way.
      setConnection(source.readyState === EventSource.CLOSED ? "closed" : "reconnecting");
    };

    return () => source.close();
  }, [runId, follow, router]);

  const waiting = !isRunFinished(status);

  return (
    <section className="mt-6">
      <div className="flex flex-wrap items-center gap-3">
        <span className="rounded bg-foreground/10 px-2 py-0.5 text-xs">{status}</span>
        {waiting && connection === "reconnecting" && (
          <span className="text-xs text-amber-700 dark:text-amber-300">
            Connection lost — retrying. The run carries on without this page.
          </span>
        )}
        {waiting && connection === "closed" && (
          <span className="text-xs text-red-600 dark:text-red-400">
            Not following this run any more. Reload to pick it up again.
          </span>
        )}
      </div>

      <ol className="mt-4 space-y-3">
        {steps.map((step) => (
          <li key={step.ordinal} className="rounded border border-foreground/15 p-3">
            <div className="flex flex-wrap items-center gap-2 text-xs text-foreground/50">
              <span className="font-mono">#{step.ordinal}</span>
              <span>iteration {step.iteration}</span>
              <span className="font-medium text-foreground/80">{stepLabel(step.type)}</span>
              {step.duration_ms !== null && <span className="ml-auto">{step.duration_ms} ms</span>}
            </div>
            <pre className="mt-2 overflow-x-auto text-sm whitespace-pre-wrap">{stepBody(step)}</pre>
          </li>
        ))}
      </ol>

      {steps.length === 0 && (
        <p className="mt-4 text-sm text-foreground/60">
          {waiting ? "Nothing has happened yet." : "This run recorded no steps."}
        </p>
      )}
    </section>
  );
}
