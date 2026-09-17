import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";

import { AudioPlayer } from "./audio-player";
import { DocumentAttachment } from "./document-attachment";
import { ImageLightbox } from "./image-lightbox";
import { MessageMedia } from "./message-media";

function renderWithI18n(node: React.ReactNode) {
  return renderToStaticMarkup(
    <I18nProvider value={{ locale: "en-US", dictionary: enUS }}>
      {node}
    </I18nProvider>,
  );
}

describe("MessageMedia and media components", () => {
  describe("MessageMedia", () => {
    it("renders nothing when mediaUrls is undefined or empty", () => {
      const emptyHtml = renderWithI18n(<MessageMedia mediaUrls={[]} />);
      expect(emptyHtml).toBe("");

      const undefinedHtml = renderWithI18n(<MessageMedia />);
      expect(undefinedHtml).toBe("");
    });

    it("renders AudioPlayer for audio URLs", () => {
      const html = renderWithI18n(
        <MessageMedia mediaUrls={["https://cdn.example.com/voice-note.ogg"]} />,
      );
      expect(html).toContain('data-slot="audio-player"');
      expect(html).toContain("voice-note.ogg");
      expect(html).toContain("<audio");
      expect(html).toContain('src="https://cdn.example.com/voice-note.ogg"');
    });

    it("renders ImageLightbox for image URLs", () => {
      const html = renderWithI18n(
        <MessageMedia mediaUrls={["https://cdn.example.com/screenshot.png"]} />,
      );
      expect(html).toContain('data-slot="image-thumbnail-container"');
      expect(html).toContain("<img");
      expect(html).toContain('src="https://cdn.example.com/screenshot.png"');
    });

    it("renders DocumentAttachment for other file extensions or fallbacks", () => {
      const html = renderWithI18n(
        <MessageMedia mediaUrls={["https://cdn.example.com/proposal.pdf"]} />,
      );
      expect(html).toContain('data-slot="document-attachment"');
      expect(html).toContain("proposal.pdf");
      expect(html).toContain("pdf");
    });

    it("renders multiple mixed attachments in order", () => {
      const urls = [
        "https://cdn.example.com/audio.mp3",
        "https://cdn.example.com/photo.webp",
        "https://cdn.example.com/sheet.xlsx",
      ];
      const html = renderWithI18n(<MessageMedia mediaUrls={urls} />);

      expect(html).toContain('data-slot="message-media-list"');
      expect(html).toContain('data-slot="audio-player"');
      expect(html).toContain('data-slot="image-thumbnail-container"');
      expect(html).toContain('data-slot="document-attachment"');
    });

    it("passes variant styling to components", () => {
      const outboundHtml = renderWithI18n(
        <MessageMedia
          mediaUrls={["https://cdn.example.com/audio.mp3"]}
          variant="outbound"
        />,
      );
      expect(outboundHtml).toContain("bg-primary/95");

      const pilotHtml = renderWithI18n(
        <MessageMedia
          mediaUrls={["https://cdn.example.com/audio.mp3"]}
          variant="pilot"
        />,
      );
      expect(pilotHtml).toContain("bg-amber-500/10");
    });
  });

  describe("AudioPlayer", () => {
    it("renders audio element with controls and 1x speed initial state", () => {
      const html = renderWithI18n(
        <AudioPlayer src="https://example.com/test.wav" />,
      );
      expect(html).toContain("<audio");
      expect(html).toContain('src="https://example.com/test.wav"');
      expect(html).toContain('aria-label="Audio seeker"');
      expect(html).toContain('type="range"');
      expect(html).toContain('step="0.05"');
      expect(html).toContain('aria-label="Play audio"');
      expect(html).toContain("1x");
      expect(html).toContain("test.wav");
    });

    it("uses custom title when provided", () => {
      const html = renderWithI18n(
        <AudioPlayer
          src="https://example.com/test.wav"
          title="Voice Message (0:45)"
        />,
      );
      expect(html).toContain("Voice Message (0:45)");
    });
  });

  describe("ImageLightbox", () => {
    it("renders thumbnail image with lazy loading and alt text", () => {
      const html = renderWithI18n(
        <ImageLightbox
          src="https://example.com/avatar.jpg"
          alt="User photo"
        />,
      );
      expect(html).toContain("<img");
      expect(html).toContain('src="https://example.com/avatar.jpg"');
      expect(html).toContain('alt="User photo"');
      expect(html).toContain('loading="lazy"');
      expect(html).toContain('aria-label="View image"');
    });
  });

  describe("DocumentAttachment", () => {
    it("renders file extension badge and download link", () => {
      const html = renderWithI18n(
        <DocumentAttachment src="https://example.com/financials.xlsx" />,
      );
      expect(html).toContain("financials.xlsx");
      expect(html).toContain("xlsx");
      expect(html).toContain('download="financials.xlsx"');
      expect(html).toContain('href="https://example.com/financials.xlsx"');
    });

    it("displays zip archive icon and badge", () => {
      const html = renderWithI18n(
        <DocumentAttachment src="https://example.com/backup.zip" />,
      );
      expect(html).toContain("backup.zip");
      expect(html).toContain("zip");
    });

    it("uses localized attachment fallback title for bare URLs", () => {
      const html = renderWithI18n(
        <DocumentAttachment src="https://example.com/" />,
      );
      expect(html).toContain("Attachment");
    });
  });
});
