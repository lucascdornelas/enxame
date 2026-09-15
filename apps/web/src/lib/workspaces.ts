/**
 * Utilities for workspace identifiers, validation and cookie persistence.
 */

export const WORKSPACE_COOKIE_NAME = "enxame_workspace_id";

/**
 * Normalizes an arbitrary human-entered workspace name into a valid URL slug:
 * lowercase, accents stripped, alphanumeric and hyphens only.
 */
export function slugifyWorkspaceName(name: string): string {
  return name
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "") // strip diacritics
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-") // replace non-alphanumeric with hyphen
    .replace(/^-+|-+$/g, ""); // strip leading/trailing hyphens
}

/**
 * Validates whether a slug adheres to the API schema requirement:
 * 1-64 characters matching ^[a-z0-9-]+$
 */
export function isValidWorkspaceSlug(slug: string): boolean {
  if (!slug || slug.length > 64) return false;
  return /^[a-z0-9-]+$/.test(slug);
}

/**
 * Stores the chosen workspace ID in a first-party cookie for proxy propagation.
 */
export function setWorkspaceCookie(workspaceId: string): void {
  if (typeof document === "undefined") return;
  document.cookie = `${WORKSPACE_COOKIE_NAME}=${encodeURIComponent(workspaceId)}; path=/; max-age=31536000; SameSite=Lax`;
}

/**
 * Reads the active workspace ID from the browser's cookies if available.
 */
export function getWorkspaceCookie(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${WORKSPACE_COOKIE_NAME}=([^;]+)`));
  return match ? decodeURIComponent(match[1]) : null;
}
