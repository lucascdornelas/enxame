"use client";

import { DownloadIcon, Loader2Icon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n/context";
import { api } from "@/lib/api";

export function ExportBlueprintButton() {
  const { t } = useI18n();
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleExport = async () => {
    setExporting(true);
    setError(null);
    try {
      const { yaml, filename } = await api.exportBlueprint();
      const blob = new Blob([yaml], { type: "application/x-yaml;charset=utf-8" });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export blueprint");
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="flex items-center gap-2">
      {error && (
        <span role="alert" className="text-xs text-destructive">
          {error}
        </span>
      )}
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={handleExport}
        disabled={exporting}
      >
        {exporting ? (
          <>
            <Loader2Icon className="size-4 animate-spin mr-1.5" />
            {t("topology.exportingBlueprint")}
          </>
        ) : (
          <>
            <DownloadIcon className="size-4 mr-1.5" />
            {t("topology.exportBlueprint")}
          </>
        )}
      </Button>
    </div>
  );
}
