import { describeFailure } from "@/i18n/errors";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { failureFrom } from "@/lib/forms";

/**
 * What a screen shows when the list it exists to show could not be fetched.
 *
 * Without it, a server component that throws hands the request to Next's error boundary,
 * which in a production build replaces the message with "an error occurred in the Server
 * Components render" and a digest — so the one screen an operator opens to find out whether
 * the stack is up answers with a sentence about React. The client had already turned the
 * failure into a transport message or into the API's own refusal, and that is thrown away at
 * exactly the moment it is worth most.
 *
 * Rendered from the page rather than from an `error.tsx` for that reason: the boundary is a
 * client component and receives the sanitised error, while this runs in the render that
 * caught it and still has the whole of it.
 *
 * `title` arrives already translated. The caller is the page, which knows what it is a page
 * *of*; this component would have to be told a key and would then be a second place where
 * screens are named.
 */
export async function ApiFailure({ title, error }: { title: string; error: unknown }) {
  const { dictionary } = await messages();
  const failure = failureFrom(error);

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">{title}</h1>
      <div className="mt-6 rounded border border-red-600/40 p-4">
        <p className="text-sm font-medium text-red-600 dark:text-red-400">
          {t(dictionary, "error.screenCouldNotRead")}
        </p>
        <p className="mt-2 text-sm text-foreground/70">
          {describeFailure(failure, (key, values) => t(dictionary, key, values))}
        </p>
        {failure.source === "transport" && (
          <p className="mt-2 text-xs text-foreground/60">
            {t(dictionary, "error.nothingAnswered")}
          </p>
        )}
      </div>
    </main>
  );
}
