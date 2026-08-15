import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { type Dictionary, type MessageKey, t } from "@/i18n/dictionaries";
import { type OutcomeTone, type RunOutcome, outcomeTone, runBands } from "@/lib/runs";

/**
 * A month of one agent's runs, as a bar segmented by how they ended.
 *
 * The dashboard already carries the counts, and four numeric columns are four subtractions
 * away from the question an operator actually opens the screen with: *is this agent having a
 * bad month?* The shape answers it before the numbers are read — a strip that is mostly dark
 * is fine, a strip with a red third is the row to click.
 *
 * Deliberately not a chart: no axis, no legend, no library. It is one row of divs whose widths
 * are percentages, which is the entire mechanism, and it degrades to a hoverable list of counts
 * on a reader that does not paint backgrounds.
 *
 * The arithmetic — ordering, dropping empty bands, tolerating a status this build has never
 * heard of — is in `lib/runs.ts` where there is a test suite. What is left here is colour.
 */

/**
 * One fill per tone, and each is an argument.
 *
 * `ok` is the foreground rather than a green: it is the ordinary case, and a screen where the
 * ordinary case is coloured teaches an operator to ignore colour. `bad` is the palette's own
 * `destructive`, so it moves with the theme. `warn` is amber, the word this interface has used
 * for "worth a look, not broken" since Phase 4. `quiet` covers the states that are not
 * outcomes yet — a run still going is not news — and they share one band because three shades
 * of grey in a 6px bar is a distinction nobody can see. The tooltip still names each one.
 *
 * By tone rather than by status because `RunStatusBadge` reads the same tones: the day
 * `exhausted` stops being amber it should stop in both places at once.
 */
const BAND_FILL: Record<OutcomeTone, string> = {
  ok: "bg-foreground",
  bad: "bg-destructive",
  warn: "bg-amber-500",
  quiet: "bg-muted-foreground/40",
};

/**
 * Legend words, and plural in the languages that inflect.
 *
 * Written as `succeeded: 7` rather than `7 succeeded` because of what the first draft read
 * like in Portuguese: `7 concluída` — a count against a singular participle, and `7 concluídas`
 * would then be wrong for a band of one. Naming the outcome first makes the number a value
 * rather than a subject, which is grammatical at every count in both languages, and it is how
 * a legend is read anyway.
 */
const BAND_LABELS: Record<RunOutcome, MessageKey> = {
  succeeded: "outcome.succeeded",
  failed: "outcome.failed",
  exhausted: "outcome.exhausted",
  cancelled: "outcome.cancelled",
  running: "outcome.running",
  pending: "outcome.pending",
};

export function RunStrip({
  runs,
  dictionary,
}: {
  runs: Record<string, number>;
  dictionary: Dictionary;
}) {
  const { bands, total } = runBands(runs);

  if (total === 0) {
    return <span className="text-xs text-muted-foreground">{t(dictionary, "home.noRuns")}</span>;
  }

  return (
    <div
      // One accessible name for the whole bar rather than one per band: a screen reader
      // walking six labelled slivers is being read a table it already has.
      role="img"
      aria-label={bands
        .map((band) => `${t(dictionary, BAND_LABELS[band.outcome])}: ${band.count}`)
        .join(", ")}
      className="flex h-1.5 w-full min-w-24 overflow-hidden rounded-full bg-muted"
    >
      {bands.map((band) => (
        <Tooltip key={band.outcome}>
          <TooltipTrigger asChild>
            <div
              className={BAND_FILL[outcomeTone(band.outcome)]}
              // Percentages rather than flex-grow: the widths have to be the shares, and a
              // `flex-1` band would take the space its neighbours did not want.
              style={{ width: `${band.share * 100}%` }}
            />
          </TooltipTrigger>
          <TooltipContent>
            {t(dictionary, BAND_LABELS[band.outcome])}:{" "}
            <span className="font-mono tabular-nums">{band.count}</span>
          </TooltipContent>
        </Tooltip>
      ))}
    </div>
  );
}
