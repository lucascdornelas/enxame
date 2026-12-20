import { describe, expect, it } from "vitest";

import {
  formatAudioDuration,
  getFileExtension,
  getFileNameFromUrl,
  getMediaType,
} from "./media";

describe("media helpers", () => {
  describe("getMediaType", () => {
    it("detects audio formats from extension", () => {
      expect(getMediaType("https://cdn.example.com/voice-123.ogg")).toBe("audio");
      expect(getMediaType("https://cdn.example.com/audio/message.opus")).toBe("audio");
      expect(getMediaType("https://cdn.example.com/recording.mp3?token=abc")).toBe("audio");
      expect(getMediaType("https://cdn.example.com/sound.wav")).toBe("audio");
      expect(getMediaType("https://cdn.example.com/voice.m4a")).toBe("audio");
      expect(getMediaType("https://cdn.example.com/clip.aac")).toBe("audio");
      expect(getMediaType("https://cdn.example.com/track.flac")).toBe("audio");
    });

    it("detects audio formats from mime type query parameters or data URLs", () => {
      expect(getMediaType("data:audio/ogg;base64,GkXfo59ChoEBQveBAULnx570UXk...")).toBe("audio");
      expect(getMediaType("https://api.telegram.org/file/bot123/voice?mime=audio/ogg")).toBe("audio");
      expect(getMediaType("https://graph.facebook.com/v19.0/12345?content-type=audio/mpeg")).toBe("audio");
    });

    it("detects image formats from extension", () => {
      expect(getMediaType("https://cdn.example.com/photo.jpg")).toBe("image");
      expect(getMediaType("https://cdn.example.com/picture.jpeg?width=400")).toBe("image");
      expect(getMediaType("https://cdn.example.com/screenshot.png")).toBe("image");
      expect(getMediaType("https://cdn.example.com/banner.webp")).toBe("image");
      expect(getMediaType("https://cdn.example.com/animation.gif")).toBe("image");
      expect(getMediaType("https://cdn.example.com/logo.svg")).toBe("image");
      expect(getMediaType("https://cdn.example.com/art.avif")).toBe("image");
    });

    it("detects image formats from mime type or data URLs", () => {
      expect(getMediaType("data:image/png;base64,iVBORw0KGgoAAAANS...")).toBe("image");
      expect(getMediaType("https://api.example.com/media/download?mime_type=image/jpeg")).toBe("image");
    });

    it("falls back to document for other files or unknown formats", () => {
      expect(getMediaType("https://cdn.example.com/contract.pdf")).toBe("document");
      expect(getMediaType("https://cdn.example.com/sheet.xlsx")).toBe("document");
      expect(getMediaType("https://cdn.example.com/data.csv")).toBe("document");
      expect(getMediaType("https://cdn.example.com/archive.zip")).toBe("document");
      expect(getMediaType("https://cdn.example.com/unknown-resource")).toBe("document");
      expect(getMediaType("")).toBe("document");
    });
  });

  describe("getFileNameFromUrl", () => {
    it("extracts and decodes filename from URL pathname", () => {
      expect(getFileNameFromUrl("https://cdn.example.com/uploads/invoice%202026.pdf")).toBe("invoice 2026.pdf");
      expect(getFileNameFromUrl("https://cdn.example.com/files/audio_memo.ogg?auth=123")).toBe("audio_memo.ogg");
      expect(getFileNameFromUrl("https://cdn.example.com/photo.png#zoom=1")).toBe("photo.png");
    });

    it("falls back to default fallback if no filename in URL", () => {
      expect(getFileNameFromUrl("https://cdn.example.com/")).toBe("attachment");
      expect(getFileNameFromUrl("https://cdn.example.com/", "custom-file")).toBe("custom-file");
      expect(getFileNameFromUrl("data:image/png;base64,abc")).toBe("attachment");
      expect(getFileNameFromUrl("")).toBe("attachment");
    });
  });

  describe("getFileExtension", () => {
    it("extracts extension without leading dot", () => {
      expect(getFileExtension("https://example.com/test.pdf")).toBe("pdf");
      expect(getFileExtension("https://example.com/archive.tar.gz")).toBe("gz");
      expect(getFileExtension("https://example.com/audio.OGG?query=1")).toBe("ogg");
      expect(getFileExtension("https://example.com/nofile")).toBe("");
    });
  });

  describe("formatAudioDuration", () => {
    it("formats seconds to m:ss and h:mm:ss", () => {
      expect(formatAudioDuration(0)).toBe("0:00");
      expect(formatAudioDuration(9)).toBe("0:09");
      expect(formatAudioDuration(45)).toBe("0:45");
      expect(formatAudioDuration(65)).toBe("1:05");
      expect(formatAudioDuration(725)).toBe("12:05");
      expect(formatAudioDuration(3665)).toBe("1:01:05");
    });

    it("handles negative, null, or invalid inputs safely", () => {
      expect(formatAudioDuration(-5)).toBe("0:00");
      expect(formatAudioDuration(Number.NaN)).toBe("0:00");
      expect(formatAudioDuration(Number.POSITIVE_INFINITY)).toBe("0:00");
    });
  });
});
