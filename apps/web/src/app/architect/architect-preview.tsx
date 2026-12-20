"use client";

import {
  CheckIcon,
  Code2Icon,
  CopyIcon,
  DownloadIcon,
  NetworkIcon,
  SparklesIcon,
} from "lucide-react";
import { useMemo, useState } from "react";

import { TopologyGraph } from "@/app/topology/topology-graph";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n/context";
import { blueprintToTopology } from "@/lib/architect";

import { ProvisionSolutionDialog } from "./provision-solution-dialog";

export interface ArchitectPreviewProps {
  draftYaml: string | null;
  activeTab: "graph" | "yaml";
  onTabChange: (tab: "graph" | "yaml") => void;
}

export function ArchitectPreview({
  draftYaml,
  activeTab,
  onTabChange,
}: ArchitectPreviewProps) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const [provisionOpen, setProvisionOpen] = useState(false);

  const topology = useMemo(() => {
    return blueprintToTopology(draftYaml ?? "");
  }, [draftYaml]);

  const handleCopy = async () => {
    if (!draftYaml) return;
    try {
      await navigator.clipboard.writeText(draftYaml);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard write fallback
    }
  };

  const handleExport = () => {
    if (!draftYaml) return;
    const blob = new Blob([draftYaml], { type: "application/x-yaml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "blueprint.yaml";
    a.click();
    URL.revokeObjectURL(url);
  };

  const hasNodes = topology.nodes.length > 0;

  return (
    <div className="flex h-full flex-col bg-muted/10">
      {/* Toolbar */}
      <div className="flex items-center justify-between border-b bg-background px-4 py-3">
        <div className="flex items-center gap-2">
          <SparklesIcon className="size-4 text-primary" />
          <h3 className="text-sm font-semibold">{t("architect.previewTitle")}</h3>
        </div>

        <div className="flex items-center gap-2">
          {/* View Mode Toggle */}
          <div className="flex items-center rounded-lg border bg-muted/50 p-0.5">
            <Button
              type="button"
              variant={activeTab === "graph" ? "secondary" : "ghost"}
              size="xs"
              className="h-7 gap-1.5 text-xs"
              onClick={() => onTabChange("graph")}
            >
              <NetworkIcon className="size-3.5" />
              <span>{t("architect.viewGraph")}</span>
            </Button>
            <Button
              type="button"
              variant={activeTab === "yaml" ? "secondary" : "ghost"}
              size="xs"
              className="h-7 gap-1.5 text-xs"
              onClick={() => onTabChange("yaml")}
            >
              <Code2Icon className="size-3.5" />
              <span>{t("architect.viewYaml")}</span>
            </Button>
          </div>

          {/* Copy YAML Button */}
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="h-7 gap-1.5 text-xs"
            onClick={handleCopy}
            disabled={!draftYaml}
            title={t("architect.copyYaml")}
          >
            {copied ? (
              <>
                <CheckIcon className="size-3.5 text-emerald-600" />
                <span className="text-emerald-600">{t("architect.copied")}</span>
              </>
            ) : (
              <>
                <CopyIcon className="size-3.5" />
                <span>{t("architect.copyYaml")}</span>
              </>
            )}
          </Button>

          {/* Export Blueprint Button */}
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="h-7 gap-1.5 text-xs"
            onClick={handleExport}
            disabled={!draftYaml}
            title={t("architect.exportBlueprint")}
          >
            <DownloadIcon className="size-3.5" />
            <span className="hidden sm:inline">{t("architect.exportBlueprint")}</span>
          </Button>

          {/* Apply Structure Button */}
          <Button
            type="button"
            variant="default"
            size="xs"
            className="h-7 gap-1.5 text-xs"
            onClick={() => setProvisionOpen(true)}
            disabled={!draftYaml}
            title={t("architect.applyStructure")}
          >
            <SparklesIcon className="size-3.5" />
            <span className="font-medium">{t("architect.applyStructure")}</span>
          </Button>
        </div>
      </div>

      {/* Content Canvas */}
      <div className="relative flex-1 overflow-hidden p-4">
        {activeTab === "graph" ? (
          hasNodes ? (
            <div className="h-full w-full">
              <TopologyGraph topology={topology} interactivePanel={false} />
            </div>
          ) : (
            <div className="flex h-full flex-col items-center justify-center rounded-lg border border-dashed bg-card/40 p-8 text-center">
              <div className="mb-3 flex size-10 items-center justify-center rounded-full bg-muted text-muted-foreground">
                <NetworkIcon className="size-5" />
              </div>
              <p className="max-w-xs text-xs text-muted-foreground">
                {t("architect.noBlueprintYet")}
              </p>
            </div>
          )
        ) : (
          <div className="h-full w-full overflow-hidden rounded-lg border bg-card">
            {draftYaml ? (
              <pre className="h-full overflow-auto p-4 font-mono text-xs text-foreground">
                <code>{draftYaml}</code>
              </pre>
            ) : (
              <div className="flex h-full items-center justify-center p-8 text-center text-xs text-muted-foreground">
                {t("architect.noBlueprintYet")}
              </div>
            )}
          </div>
        )}
      </div>

      {provisionOpen && (
        <ProvisionSolutionDialog
          open={provisionOpen}
          onOpenChange={setProvisionOpen}
          draftYaml={draftYaml ?? ""}
        />
      )}
    </div>
  );
}
