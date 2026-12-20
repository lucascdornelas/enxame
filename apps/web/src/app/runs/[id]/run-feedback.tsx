"use client";

import { useState } from "react";
import { CheckIcon, ChevronDownIcon, ChevronUpIcon, ThumbsDownIcon, ThumbsUpIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type RunFeedback, type RunFeedbackRating } from "@/lib/api";
import { failureFrom } from "@/lib/forms";
import { utcStamp } from "@/lib/runs";

interface RunFeedbackCardProps {
  runId: string;
  initialFeedback: RunFeedback | null;
  isTerminal?: boolean;
}

export function RunFeedbackCard({
  runId,
  initialFeedback,
  isTerminal = true,
}: RunFeedbackCardProps) {
  const { t } = useI18n();

  const [rating, setRating] = useState<RunFeedbackRating | null>(initialFeedback?.rating ?? null);
  const [correctedOutput, setCorrectedOutput] = useState(initialFeedback?.corrected_output ?? "");
  const [operatorNotes, setOperatorNotes] = useState(initialFeedback?.operator_notes ?? "");
  const [isDetailsOpen, setIsDetailsOpen] = useState(
    Boolean(initialFeedback?.corrected_output || initialFeedback?.operator_notes),
  );
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(initialFeedback?.updated_at ?? null);

  async function persistFeedback(newRating: RunFeedbackRating, newOutput: string, newNotes: string) {
    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      const result = await api.submitRunFeedback(runId, {
        rating: newRating,
        corrected_output: newOutput.trim() ? newOutput.trim() : null,
        operator_notes: newNotes.trim() ? newNotes.trim() : null,
      });
      setSavedAt(result.updated_at);
    } catch (thrown) {
      setErrorMessage(describeFailure(failureFrom(thrown), t));
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleRatingClick(chosenRating: RunFeedbackRating) {
    if (!isTerminal) return;
    setRating(chosenRating);
    if (chosenRating === "negative") {
      setIsDetailsOpen(true);
    }
    await persistFeedback(chosenRating, correctedOutput, operatorNotes);
  }

  async function handleSaveDetails() {
    if (!rating) {
      setErrorMessage(t("runs.feedback.selectRatingPrompt"));
      return;
    }
    await persistFeedback(rating, correctedOutput, operatorNotes);
  }

  return (
    <Card className="mt-6 border-border/80 bg-card">
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="text-base font-semibold">{t("runs.feedback.title")}</CardTitle>
          {savedAt && (
            <Badge variant="outline" className="border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-mono text-xs">
              <CheckIcon className="mr-1 size-3" />
              {t("runs.feedback.saved")} · {utcStamp(savedAt)}
            </Badge>
          )}
        </div>
        <p className="text-xs text-muted-foreground">{t("runs.feedback.description")}</p>
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Rating Buttons */}
        <div className="flex items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!isTerminal || isSubmitting}
            onClick={() => handleRatingClick("positive")}
            className={`gap-1.5 transition-colors ${
              rating === "positive"
                ? "border-emerald-500/60 bg-emerald-500/15 text-emerald-700 hover:bg-emerald-500/20 dark:text-emerald-300"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <ThumbsUpIcon className="size-4" />
            <span>{t("runs.feedback.positive")}</span>
          </Button>

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!isTerminal || isSubmitting}
            onClick={() => handleRatingClick("negative")}
            className={`gap-1.5 transition-colors ${
              rating === "negative"
                ? "border-destructive/60 bg-destructive/15 text-destructive hover:bg-destructive/20"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <ThumbsDownIcon className="size-4" />
            <span>{t("runs.feedback.negative")}</span>
          </Button>
        </div>

        {/* Collapsible Area for Corrected Output & Operator Notes */}
        <Collapsible open={isDetailsOpen} onOpenChange={setIsDetailsOpen} className="space-y-3">
          <CollapsibleTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-auto p-0 text-xs text-muted-foreground hover:text-foreground"
            >
              {isDetailsOpen ? (
                <ChevronUpIcon className="mr-1 size-3.5" />
              ) : (
                <ChevronDownIcon className="mr-1 size-3.5" />
              )}
              {isDetailsOpen
                ? t("runs.feedback.hideDetails")
                : t("runs.feedback.toggleDetails")}
            </Button>
          </CollapsibleTrigger>

          <CollapsibleContent className="space-y-3 pt-1">
            <div className="space-y-1.5">
              <Label htmlFor="corrected-output" className="text-xs font-medium">
                {t("runs.feedback.correctedOutput")}
              </Label>
              <Textarea
                id="corrected-output"
                rows={3}
                disabled={!isTerminal || isSubmitting}
                placeholder={t("runs.feedback.correctedOutputPlaceholder")}
                value={correctedOutput}
                onChange={(e) => setCorrectedOutput(e.target.value)}
                className="resize-y text-xs"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="operator-notes" className="text-xs font-medium">
                {t("runs.feedback.operatorNotes")}
              </Label>
              <Textarea
                id="operator-notes"
                rows={2}
                disabled={!isTerminal || isSubmitting}
                placeholder={t("runs.feedback.operatorNotesPlaceholder")}
                value={operatorNotes}
                onChange={(e) => setOperatorNotes(e.target.value)}
                className="resize-y text-xs"
              />
            </div>
          </CollapsibleContent>
        </Collapsible>

        {errorMessage && (
          <p className="text-xs font-medium text-destructive">{errorMessage}</p>
        )}

        {/* Action Button */}
        <div className="flex justify-end pt-1">
          <Button
            type="button"
            size="sm"
            disabled={!isTerminal || isSubmitting || !rating}
            onClick={handleSaveDetails}
            className="min-w-28 text-xs"
          >
            {isSubmitting ? t("runs.feedback.saving") : t("runs.feedback.save")}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
