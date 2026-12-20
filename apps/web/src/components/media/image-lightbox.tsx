"use client";

import { DownloadIcon, ExternalLinkIcon, ImageIcon, Loader2Icon, ZoomInIcon } from "lucide-react";
import React, { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useI18n } from "@/i18n/context";
import { getFileNameFromUrl } from "@/lib/media";
import { cn } from "@/lib/utils";

export interface ImageLightboxProps {
  src: string;
  alt?: string;
  className?: string;
  thumbnailClassName?: string;
  variant?: "inbound" | "outbound" | "pilot";
}

export function ImageLightbox({
  src,
  alt,
  className,
  thumbnailClassName,
  variant = "inbound",
}: ImageLightboxProps) {
  const { t } = useI18n();
  const [isOpen, setIsOpen] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [hasError, setHasError] = useState(false);

  const fileName = alt || getFileNameFromUrl(src, "image");

  const isOutbound = variant === "outbound";
  const isPilot = variant === "pilot";

  return (
    <>
      <div
        data-slot="image-thumbnail-container"
        className={cn(
          "group relative inline-block rounded-lg overflow-hidden border transition-colors",
          isOutbound
            ? "border-primary-foreground/30"
            : isPilot
              ? "border-amber-500/40"
              : "border-border/40",
          className,
        )}
      >
        {/* Thumbnail button trigger */}
        <button
          type="button"
          onClick={() => {
            if (!hasError) setIsOpen(true);
          }}
          disabled={hasError}
          className={cn(
            "relative block overflow-hidden rounded-lg transition-transform focus:outline-hidden focus-visible:ring-2 focus-visible:ring-ring cursor-pointer disabled:cursor-not-allowed",
            thumbnailClassName || "max-w-[280px] sm:max-w-[340px] max-h-[220px]",
          )}
          aria-label={t("threads.viewImage")}
        >
          {/* Skeleton placeholder while loading */}
          {isLoading && !hasError && (
            <div className="absolute inset-0 flex items-center justify-center bg-muted/70 animate-pulse min-h-[120px] min-w-[160px]">
              <Loader2Icon className="size-5 animate-spin text-muted-foreground/60" />
            </div>
          )}

          {/* Actual image */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={src}
            alt={fileName}
            loading="lazy"
            onLoad={() => setIsLoading(false)}
            onError={() => {
              setIsLoading(false);
              setHasError(true);
            }}
            className={cn(
              "w-full h-auto object-cover transition-all duration-200 group-hover:scale-[1.02]",
              isLoading ? "opacity-0" : "opacity-100",
              hasError ? "hidden" : "block",
            )}
          />

          {/* Error fallback */}
          {hasError && (
            <div className="flex flex-col items-center justify-center gap-1.5 p-4 bg-muted/80 text-muted-foreground min-h-[100px] min-w-[180px] text-xs">
              <ImageIcon className="size-6 text-muted-foreground/50" />
              <span>{t("threads.imageFailed")}</span>
              <span className="font-mono text-[0.62rem] truncate max-w-[160px] opacity-70">
                {fileName}
              </span>
            </div>
          )}

          {/* Hover zoom overlay indicator */}
          {!isLoading && !hasError && (
            <div className="absolute inset-0 bg-black/30 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center pointer-events-none">
              <div className="bg-background/85 text-foreground rounded-full p-2 shadow-sm">
                <ZoomInIcon className="size-4" />
              </div>
            </div>
          )}
        </button>
      </div>

      {/* Lightbox Dialog Modal */}
      <Dialog open={isOpen} onOpenChange={setIsOpen}>
        <DialogContent
          size="2xl"
          className="p-3 sm:p-4 gap-3 bg-background/95 backdrop-blur-md max-h-[92vh] flex flex-col"
        >
          <DialogHeader className="flex flex-row items-center justify-between gap-4 pb-2 border-b border-border/50 pr-8">
            <div className="min-w-0">
              <DialogTitle className="text-sm font-medium truncate">
                {fileName}
              </DialogTitle>
              <DialogDescription className="sr-only">
                {t("threads.viewImage")}
              </DialogDescription>
            </div>

            <div className="flex items-center gap-1.5 shrink-0">
              <Button
                asChild
                variant="outline"
                size="sm"
                className="h-7 text-xs gap-1"
              >
                <a
                  href={src}
                  download={fileName}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <DownloadIcon className="size-3.5" />
                  <span className="hidden sm:inline">{t("threads.download")}</span>
                </a>
              </Button>

              <Button
                asChild
                variant="outline"
                size="sm"
                className="h-7 text-xs gap-1"
              >
                <a
                  href={src}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <ExternalLinkIcon className="size-3.5" />
                  <span className="hidden sm:inline">{t("threads.openNewTab")}</span>
                </a>
              </Button>
            </div>
          </DialogHeader>

          {/* Expanded image view */}
          <div className="flex-1 min-h-0 flex items-center justify-center overflow-auto p-1 bg-black/5 dark:bg-black/40 rounded-lg">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={src}
              alt={fileName}
              className="max-h-[75vh] max-w-full object-contain rounded-md shadow-lg"
            />
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
