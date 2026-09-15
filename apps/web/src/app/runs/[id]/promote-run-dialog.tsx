"use client";

import { useState } from "react";
import { BookPlusIcon, CheckIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type KnowledgeBase, type Run, type RunFeedback } from "@/lib/api";
import { failureFrom } from "@/lib/forms";
import { utcStamp } from "@/lib/runs";

interface PromoteRunDialogProps {
  run: Run;
  feedback: RunFeedback | null;
  knowledgeBases: KnowledgeBase[];
}

export function PromoteRunDialog({
  run,
  feedback,
  knowledgeBases,
}: PromoteRunDialogProps) {
  const { t } = useI18n();

  const [promotedAt, setPromotedAt] = useState<string | null>(
    run.promoted_to_knowledge_at ?? null,
  );
  const [isOpen, setIsOpen] = useState(false);
  const [selectedBaseId, setSelectedBaseId] = useState<string>(
    knowledgeBases[0]?.id ?? "",
  );

  const defaultTitle = `Case ${run.id.slice(0, 8)}`;
  const [title, setTitle] = useState(defaultTitle);

  // Pre-fill curated markdown: question + audited/corrected answer
  const suggestedContent = `# Case: ${defaultTitle}

## Customer Query / Problem
${run.input}

## Audited Solution
${feedback?.corrected_output?.trim() || run.output?.trim() || "No final response recorded."}
${feedback?.operator_notes ? `\n## Operator Audit Notes\n${feedback.operator_notes.trim()}` : ""}
`;

  const [content, setContent] = useState(suggestedContent);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handlePromote() {
    if (!selectedBaseId) {
      setErrorMessage(t("runs.promote.selectBasePlaceholder"));
      return;
    }
    if (!content.trim()) {
      return;
    }

    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      await api.promoteRunToKnowledge(run.id, {
        knowledge_base_id: selectedBaseId,
        title: title.trim() || undefined,
        content: content.trim(),
      });
      const nowIso = new Date().toISOString();
      setPromotedAt(nowIso);
      setIsOpen(false);
    } catch (thrown) {
      setErrorMessage(describeFailure(failureFrom(thrown), t));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="flex items-center gap-2">
      {promotedAt && (
        <Badge
          variant="outline"
          className="border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400 font-mono text-xs"
        >
          <CheckIcon className="mr-1 size-3" />
          {t("runs.promote.badge")} · {utcStamp(promotedAt)}
        </Badge>
      )}

      <Dialog open={isOpen} onOpenChange={setIsOpen}>
        <DialogTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="gap-1.5 text-xs text-muted-foreground hover:text-foreground"
          >
            <BookPlusIcon className="size-3.5" />
            <span>{t("runs.promote.button")}</span>
          </Button>
        </DialogTrigger>

        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle className="text-base font-semibold">
              {t("runs.promote.dialogTitle")}
            </DialogTitle>
            <DialogDescription className="text-xs text-muted-foreground">
              {t("runs.promote.dialogDescription")}
            </DialogDescription>
          </DialogHeader>

          {knowledgeBases.length === 0 ? (
            <p className="text-xs text-muted-foreground py-4">{t("runs.promote.noBases")}</p>
          ) : (
            <div className="space-y-4 py-2">
              <div className="space-y-1.5">
                <Label htmlFor="promote-kb" className="text-xs font-medium">
                  {t("runs.promote.selectBase")}
                </Label>
                <Select value={selectedBaseId} onValueChange={setSelectedBaseId}>
                  <SelectTrigger id="promote-kb" className="w-full text-xs">
                    <SelectValue placeholder={t("runs.promote.selectBasePlaceholder")} />
                  </SelectTrigger>
                  <SelectContent>
                    {knowledgeBases.map((kb) => (
                      <SelectItem key={kb.id} value={kb.id} className="text-xs">
                        {kb.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="promote-title" className="text-xs font-medium">
                  {t("runs.promote.titleLabel")}
                </Label>
                <Input
                  id="promote-title"
                  placeholder={t("runs.promote.titlePlaceholder")}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="text-xs"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="promote-content" className="text-xs font-medium">
                  {t("runs.promote.contentLabel")}
                </Label>
                <Textarea
                  id="promote-content"
                  rows={8}
                  placeholder={t("runs.promote.contentPlaceholder")}
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  className="resize-y font-mono text-xs leading-relaxed"
                />
              </div>

              {errorMessage && (
                <p className="text-xs font-medium text-destructive">{errorMessage}</p>
              )}
            </div>
          )}

          <DialogFooter className="gap-2 sm:gap-0">
            <DialogClose asChild>
              <Button type="button" variant="ghost" size="sm" className="text-xs">
                {t("runs.promote.cancel")}
              </Button>
            </DialogClose>
            {knowledgeBases.length > 0 && (
              <Button
                type="button"
                size="sm"
                disabled={isSubmitting || !selectedBaseId || !content.trim()}
                onClick={handlePromote}
                className="text-xs"
              >
                {isSubmitting ? t("runs.promote.submitting") : t("runs.promote.submit")}
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
