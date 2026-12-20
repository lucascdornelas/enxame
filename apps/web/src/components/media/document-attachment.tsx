"use client";

import {
  DownloadIcon,
  ExternalLinkIcon,
  FileArchiveIcon,
  FileIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
} from "lucide-react";
import React from "react";

import { useI18n } from "@/i18n/context";
import { getFileExtension, getFileNameFromUrl } from "@/lib/media";
import { cn } from "@/lib/utils";

export interface DocumentAttachmentProps {
  src: string;
  title?: string;
  className?: string;
  variant?: "inbound" | "outbound" | "pilot";
}

export function DocumentAttachment({
  src,
  title,
  className,
  variant = "inbound",
}: DocumentAttachmentProps) {
  const { t } = useI18n();

  const fileName = title || getFileNameFromUrl(src, t("threads.attachment"));
  const ext = getFileExtension(src);

  const isOutbound = variant === "outbound";
  const isPilot = variant === "pilot";

  function renderIcon() {
    switch (ext) {
      case "pdf":
      case "doc":
      case "docx":
      case "txt":
      case "md":
        return <FileTextIcon className="size-4 shrink-0 text-red-500 dark:text-red-400" />;
      case "xls":
      case "xlsx":
      case "csv":
      case "tsv":
        return <FileSpreadsheetIcon className="size-4 shrink-0 text-emerald-600 dark:text-emerald-400" />;
      case "zip":
      case "tar":
      case "gz":
      case "rar":
      case "7z":
        return <FileArchiveIcon className="size-4 shrink-0 text-amber-500 dark:text-amber-400" />;
      default:
        return <FileIcon className="size-4 shrink-0 opacity-70" />;
    }
  }

  return (
    <div
      data-slot="document-attachment"
      className={cn(
        "flex items-center justify-between gap-3 p-2.5 rounded-xl border text-xs max-w-sm w-full transition-colors",
        isOutbound
          ? "bg-primary/90 text-primary-foreground border-primary-foreground/25"
          : isPilot
            ? "bg-amber-500/10 text-amber-950 dark:text-amber-100 border-amber-500/30"
            : "bg-muted/80 text-foreground border-border/60",
        className,
      )}
    >
      <div className="flex items-center gap-2 min-w-0 flex-1">
        <div
          className={cn(
            "size-8 rounded-lg flex items-center justify-center shrink-0 shadow-2xs",
            isOutbound
              ? "bg-primary-foreground/15"
              : isPilot
                ? "bg-amber-500/20"
                : "bg-background border border-border/40",
          )}
        >
          {renderIcon()}
        </div>

        <div className="min-w-0 flex-1">
          <p className="font-medium truncate font-mono text-[0.72rem] leading-snug">
            {fileName}
          </p>
          {ext && (
            <span className="text-[0.62rem] uppercase opacity-75 font-mono tracking-wider">
              {ext}
            </span>
          )}
        </div>
      </div>

      <div className="flex items-center gap-1 shrink-0">
        <a
          href={src}
          download={fileName}
          target="_blank"
          rel="noopener noreferrer"
          title={t("threads.download")}
          className={cn(
            "p-1.5 rounded-md transition-colors opacity-75 hover:opacity-100",
            isOutbound ? "hover:bg-primary-foreground/20" : "hover:bg-foreground/10",
          )}
        >
          <DownloadIcon className="size-3.5" />
          <span className="sr-only">{t("threads.download")}</span>
        </a>

        <a
          href={src}
          target="_blank"
          rel="noopener noreferrer"
          title={t("threads.openNewTab")}
          className={cn(
            "p-1.5 rounded-md transition-colors opacity-75 hover:opacity-100",
            isOutbound ? "hover:bg-primary-foreground/20" : "hover:bg-foreground/10",
          )}
        >
          <ExternalLinkIcon className="size-3.5" />
          <span className="sr-only">{t("threads.openNewTab")}</span>
        </a>
      </div>
    </div>
  );
}
