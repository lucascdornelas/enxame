import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { t } from "@/i18n/dictionaries";
import { describeFailure } from "@/i18n/errors";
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
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {/* The card is bordered in `destructive` rather than filled with it: this is a screen
          that failed to load, not a warning to dismiss, and a page-wide red panel reads as the
          product being broken when the usual cause is a container still starting. */}
      <Card className="mt-6 border-destructive/40">
        <CardHeader className="pb-2">
          <CardTitle className="text-base text-destructive">
            {t(dictionary, "error.screenCouldNotRead")}
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          <p className="text-sm text-foreground/80">
            {describeFailure(failure, (key, values) => t(dictionary, key, values))}
          </p>
          {failure.source === "transport" && (
            <p className="text-xs text-muted-foreground">
              {t(dictionary, "error.nothingAnswered")}
            </p>
          )}
        </CardContent>
      </Card>
    </main>
  );
}
