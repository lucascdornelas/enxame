import { Badge } from "@/components/ui/badge";
import { type OutcomeTone, outcomeTone } from "@/lib/runs";

/**
 * A run's status, said in the colour the rest of the interface says it in.
 *
 * The word is the API's own — `succeeded`, `failed`, `worker_lost` — and deliberately not
 * translated here: it is the value stored on the row, it appears in the logs under that name,
 * and an operator searching for what they read on screen should find it. What this adds is the
 * tone, which is the part a glance uses.
 *
 * The tones come from `lib/runs.ts`, where the run strip on the dashboard reads them too. One
 * definition, because the day `exhausted` stops being amber it should stop being amber in both
 * places without anyone having to remember the second one.
 */
const BADGE: Record<OutcomeTone, string> = {
  // The ordinary case is uncoloured on purpose: a screen that paints success teaches the eye
  // to skip colour, and then the one failure has to compete with a page of green.
  ok: "",
  bad: "border-destructive/40 bg-destructive/10 text-destructive",
  warn: "border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-300",
  quiet: "text-muted-foreground",
};

export function RunStatusBadge({ status }: { status: string }) {
  return (
    <Badge variant="outline" className={`font-mono font-normal ${BADGE[outcomeTone(status)]}`}>
      {status}
    </Badge>
  );
}
