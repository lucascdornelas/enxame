export type MediaType = "audio" | "image" | "document";

const AUDIO_EXTENSIONS = new Set([
  "ogg",
  "opus",
  "mp3",
  "wav",
  "m4a",
  "aac",
  "flac",
  "weba",
  "wma",
  "oga",
]);

const IMAGE_EXTENSIONS = new Set([
  "jpg",
  "jpeg",
  "png",
  "webp",
  "gif",
  "svg",
  "bmp",
  "avif",
  "ico",
  "tiff",
]);

/**
 * Extracts pathname safely from a URL, falling back to query/hash-stripped string.
 */
function getUrlPathname(url: string): string {
  try {
    return new URL(url, "http://localhost").pathname;
  } catch {
    return url.split("?")[0].split("#")[0];
  }
}

/**
 * Parses URL pathname and query params to identify media category:
 * "audio" for voice clips / sound files,
 * "image" for photos / graphic media,
 * "document" for PDF, spreadsheets, archives, and generic attachments.
 */
export function getMediaType(url: string): MediaType {
  if (!url || typeof url !== "string") return "document";

  const cleanUrl = url.trim().toLowerCase();

  // Data URLs: e.g. data:audio/ogg;base64,...
  if (cleanUrl.startsWith("data:")) {
    if (cleanUrl.startsWith("data:audio/")) return "audio";
    if (cleanUrl.startsWith("data:image/")) return "image";
    return "document";
  }

  // Check query params for explicit mime type or format
  try {
    const parsed = new URL(url, "http://localhost");
    const mime =
      parsed.searchParams.get("mime") ||
      parsed.searchParams.get("mime_type") ||
      parsed.searchParams.get("content-type") ||
      "";
    if (mime.startsWith("audio/")) return "audio";
    if (mime.startsWith("image/")) return "image";
  } catch {
    // Fall back to string analysis
  }

  const ext = getFileExtension(url);
  if (AUDIO_EXTENSIONS.has(ext)) return "audio";
  if (IMAGE_EXTENSIONS.has(ext)) return "image";

  return "document";
}

/**
 * Extracts clean filename from a URL path, stripping query parameters and decoding URI components.
 */
export function getFileNameFromUrl(url: string, fallback = "attachment"): string {
  if (!url || typeof url !== "string" || url.startsWith("data:")) {
    return fallback;
  }

  const pathname = getUrlPathname(url);
  const segments = pathname.split("/").filter(Boolean);
  const last = segments[segments.length - 1];
  if (!last) return fallback;

  try {
    return decodeURIComponent(last) || fallback;
  } catch {
    return last || fallback;
  }
}

/**
 * Extracts lowercase file extension (without the dot) from a URL or filename.
 */
export function getFileExtension(url: string): string {
  if (!url || typeof url !== "string") return "";

  const pathname = getUrlPathname(url);
  const lastDotIndex = pathname.lastIndexOf(".");
  if (lastDotIndex === -1 || lastDotIndex === pathname.length - 1) {
    return "";
  }
  return pathname.slice(lastDotIndex + 1).toLowerCase();
}

/**
 * Formats a duration in seconds into `m:ss` or `h:mm:ss`.
 */
export function formatAudioDuration(seconds: number): string {
  if (typeof seconds !== "number" || Number.isNaN(seconds) || !Number.isFinite(seconds) || seconds <= 0) {
    return "0:00";
  }

  const totalSeconds = Math.floor(seconds);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const secs = totalSeconds % 60;

  const paddedSecs = secs.toString().padStart(2, "0");

  if (hours > 0) {
    const paddedMins = minutes.toString().padStart(2, "0");
    return `${hours}:${paddedMins}:${paddedSecs}`;
  }

  return `${minutes}:${paddedSecs}`;
}
