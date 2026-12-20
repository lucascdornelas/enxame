"use client";

import React from "react";

import { AudioPlayer } from "@/components/media/audio-player";
import { DocumentAttachment } from "@/components/media/document-attachment";
import { ImageLightbox } from "@/components/media/image-lightbox";
import { getMediaType } from "@/lib/media";
import { cn } from "@/lib/utils";

export interface MessageMediaProps {
  mediaUrls?: string[];
  variant?: "inbound" | "outbound" | "pilot";
  className?: string;
}

export function MessageMedia({
  mediaUrls,
  variant = "inbound",
  className,
}: MessageMediaProps) {
  if (!mediaUrls || mediaUrls.length === 0) return null;

  return (
    <div
      data-slot="message-media-list"
      className={cn("flex flex-col gap-2 pt-1", className)}
    >
      {mediaUrls.map((url, index) => {
        const type = getMediaType(url);

        switch (type) {
          case "audio":
            return (
              <AudioPlayer
                key={`${url}-${index}`}
                src={url}
                variant={variant}
              />
            );
          case "image":
            return (
              <ImageLightbox
                key={`${url}-${index}`}
                src={url}
                variant={variant}
              />
            );
          case "document":
          default:
            return (
              <DocumentAttachment
                key={`${url}-${index}`}
                src={url}
                variant={variant}
              />
            );
        }
      })}
    </div>
  );
}

export { AudioPlayer } from "@/components/media/audio-player";
export { DocumentAttachment } from "@/components/media/document-attachment";
export { ImageLightbox } from "@/components/media/image-lightbox";
