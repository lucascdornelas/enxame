import { describeFailure, failureFrom } from "@/lib/forms";

/**
 * What a screen shows when the list it exists to show could not be fetched.
 *
 * Without it, a server component that throws hands the request to Next's error boundary,
 * which in a production build replaces the message with "an error occurred in the Server
 * Components render" and a digest — so the one screen an operator opens to find out whether
 * the stack is up answers with a sentence about React. The client had already turned the
 * failure into `the request did not complete: fetch failed` or into the API's own `detail`,
 * and that is thrown away at exactly the moment it is worth most.
 *
 * Rendered from the page rather than from an `error.tsx` for that reason: the boundary is a
 * client component and receives the sanitised error, while this runs in the render that
 * caught it and still has the whole of it.
 */
export function ApiFailure({ title, error }: { title: string; error: unknown }) {
  const failure = failureFrom(error);

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">{title}</h1>
      <div className="mt-6 rounded border border-red-600/40 p-4">
        <p className="text-sm font-medium text-red-600 dark:text-red-400">
          This screen could not read the API.
        </p>
        <p className="mt-2 text-sm text-foreground/70">{describeFailure(failure)}</p>
        {failure.source === "transport" && (
          <p className="mt-2 text-xs text-foreground/60">
            Nothing answered at all, which usually means the API container is not running.
          </p>
        )}
      </div>
    </main>
  );
}
