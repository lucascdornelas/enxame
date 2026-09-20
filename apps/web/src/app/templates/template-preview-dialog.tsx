"use client";

import {
  ArrowRightIcon,
  BotIcon,
  ClockIcon,
  DatabaseIcon,
  KeyIcon,
  Loader2Icon,
  SparklesIcon,
  WrenchIcon,
  ZapIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useI18n } from "@/i18n/context";
import { api, type TemplateDetail, type TemplateSummary } from "@/lib/api";

function nodeIcon(type: string) {
  switch (type.toLowerCase()) {
    case "trigger":
      return <ZapIcon className="size-3.5 text-amber-500" />;
    case "agent":
      return <BotIcon className="size-3.5 text-blue-500" />;
    case "tool":
      return <WrenchIcon className="size-3.5 text-emerald-500" />;
    case "knowledge_base":
      return <DatabaseIcon className="size-3.5 text-purple-500" />;
    default:
      return <BotIcon className="size-3.5 text-muted-foreground" />;
  }
}

export function TemplatePreviewDialog({
  template,
  open,
  onOpenChange,
  onUseTemplate,
}: {
  template: TemplateSummary | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onUseTemplate: (template: TemplateSummary) => void;
}) {
  const { t } = useI18n();
  const [loadedDetail, setLoadedDetail] = useState<TemplateDetail | null>(null);

  useEffect(() => {
    if (!open || !template) return;

    let active = true;
    api
      .getTemplate(template.slug)
      .then((data) => {
        if (active) setLoadedDetail(data);
      })
      .catch(() => {
        // Fallback to summary info if detail fails
      });

    return () => {
      active = false;
    };
  }, [open, template]);

  if (!template) return null;

  const detail = loadedDetail?.slug === template.slug ? loadedDetail : null;
  const loading = open && !detail;

  const preview = detail?.architecture_preview ?? template.architecture_preview;
  const variables = detail?.variables ?? [];

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="2xl" className="max-h-[88vh] overflow-y-auto">
        <DialogHeader className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline" className="font-normal text-xs">
              {template.category}
            </Badge>
            <Badge
              variant="secondary"
              className="font-normal text-xs text-muted-foreground"
            >
              {template.difficulty}
            </Badge>
            <span className="flex items-center gap-1 text-xs text-muted-foreground">
              <ClockIcon className="size-3.5" />
              {template.estimated_setup_time}
            </span>
          </div>
          <DialogTitle className="text-xl">{template.title}</DialogTitle>
          <DialogDescription className="text-sm text-foreground/80">
            {template.summary}
          </DialogDescription>
        </DialogHeader>

        {template.roi_highlight && (
          <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/20 bg-amber-500/10 p-3 text-xs text-amber-900 dark:text-amber-200">
            <SparklesIcon className="size-4 shrink-0 text-amber-600 dark:text-amber-400 mt-0.5" />
            <div>
              <span className="font-semibold">{t("templates.roiHighlight")}: </span>
              <span>{template.roi_highlight}</span>
            </div>
          </div>
        )}

        {/* Required Integrations */}
        {template.required_integrations.length > 0 && (
          <div className="space-y-1.5">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              {t("templates.requiredIntegrations")}
            </h4>
            <div className="flex flex-wrap gap-1.5">
              {template.required_integrations.map((item) => (
                <Badge
                  key={item}
                  variant="outline"
                  className="rounded-md border-border/80 bg-muted/40 font-mono text-xs"
                >
                  {item}
                </Badge>
              ))}
            </div>
          </div>
        )}

        {/* Topology Preview Diagram / Nodes */}
        {preview && preview.nodes && preview.nodes.length > 0 && (
          <div className="space-y-2.5 rounded-lg border bg-card/60 p-4">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                {t("templates.preview.topologyTitle")}
              </h4>
              <span className="text-[11px] text-muted-foreground">
                {preview.nodes.length} {t("templates.nodes").toLowerCase()} ·{" "}
                {preview.edges?.length ?? 0} {t("templates.connections").toLowerCase()}
              </span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
              {preview.nodes.map((node) => (
                <div
                  key={node.id}
                  className="flex items-center gap-2 rounded-md border bg-background/80 p-2 text-xs"
                >
                  {nodeIcon(node.type)}
                  <div className="min-w-0 flex-1">
                    <p className="font-medium truncate">{node.label}</p>
                    <p className="text-[10px] text-muted-foreground capitalize">
                      {node.type.replace("_", " ")}
                    </p>
                  </div>
                </div>
              ))}
            </div>

            {preview.edges && preview.edges.length > 0 && (
              <div className="mt-3 pt-3 border-t">
                <p className="text-[11px] font-medium text-muted-foreground mb-1.5">
                  {t("templates.connections")}:
                </p>
                <div className="flex flex-wrap gap-2 text-[11px]">
                  {preview.edges.map((edge, idx) => (
                    <span
                      key={idx}
                      className="inline-flex items-center gap-1 rounded bg-muted/60 px-2 py-0.5 font-mono text-muted-foreground"
                    >
                      <span>{edge.from}</span>
                      <ArrowRightIcon className="size-3 text-muted-foreground/60" />
                      <span>{edge.to}</span>
                      {edge.label && (
                        <span className="text-[10px] text-foreground font-sans">
                          ({edge.label})
                        </span>
                      )}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Configurable Variables */}
        <div className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            {t("templates.preview.variablesTitle")}
          </h4>
          <p className="text-xs text-muted-foreground">
            {t("templates.preview.variablesDesc")}
          </p>

          {loading ? (
            <div className="flex items-center justify-center p-6 text-muted-foreground">
              <Loader2Icon className="size-4 animate-spin mr-2" />
              <span className="text-xs">{t("templates.loading")}</span>
            </div>
          ) : variables.length === 0 ? (
            <p className="rounded border border-dashed p-3 text-center text-xs text-muted-foreground">
              {t("templates.preview.noVariables")}
            </p>
          ) : (
            <div className="divide-y rounded-md border text-xs">
              {variables.map((v) => (
                <div
                  key={v.name}
                  className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 p-2.5"
                >
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-medium">{v.name}</span>
                      {v.secret && (
                        <Badge
                          variant="secondary"
                          className="h-4 px-1 text-[10px] gap-0.5"
                        >
                          <KeyIcon className="size-2.5" />
                          {t("topology.importDialog.secret")}
                        </Badge>
                      )}
                      {v.required && (
                        <Badge
                          variant="destructive"
                          className="h-4 px-1 text-[10px]"
                        >
                          {t("topology.importDialog.required")}
                        </Badge>
                      )}
                    </div>
                    {v.description && (
                      <p className="text-[11px] text-muted-foreground">
                        {v.description}
                      </p>
                    )}
                  </div>
                  {v.default && (
                    <span className="text-[11px] font-mono text-muted-foreground shrink-0">
                      Default: {v.default}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        <DialogFooter className="gap-2 sm:gap-0 mt-4">
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
          >
            {t("templates.close")}
          </Button>
          <Button
            type="button"
            asChild
            variant="secondary"
            className="gap-1.5"
          >
            <Link href={`/architect?template=${encodeURIComponent(template.slug)}`}>
              <SparklesIcon className="size-4 text-primary" />
              {t("templates.customizeWithAi")}
            </Link>
          </Button>
          <Button
            type="button"
            onClick={() => {
              onOpenChange(false);
              onUseTemplate(template);
            }}
            className="gap-1.5"
          >
            <SparklesIcon className="size-4" />
            {t("templates.useTemplate")}
            <ArrowRightIcon className="size-3.5" />
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
