/**
 * Client authentication and session management for enxame.
 *
 * Handles JWT token storage in localStorage and cookies for seamless SSR and proxy requests,
 * and communicates with /api/auth/* endpoints.
 */

import { apiBase, ApiError } from "./api";

export const TOKEN_KEY = "enxame_token";

export type AuthUser = {
  id: string;
  email: string;
  name?: string | null;
  avatar_url?: string | null;
  created_at: string;
};

export type AuthTokenResponse = {
  access_token: string;
  token_type: string;
  user: AuthUser;
};

export type WorkspaceMembershipSummary = {
  workspace_id: string;
  role: "admin" | "builder" | "operator" | "viewer";
};

export type CurrentUserResponse = {
  id: string;
  email: string;
  name?: string | null;
  avatar_url?: string | null;
  created_at: string;
  active_workspace_id?: string | null;
  active_role?: "admin" | "builder" | "operator" | "viewer" | null;
  memberships: WorkspaceMembershipSummary[];
};

export type SocialAuthRequest = {
  provider: "google" | "github" | "supabase" | "firebase" | "local";
  token?: string | null;
  code?: string | null;
  redirect_uri?: string | null;
  email?: string | null;
  name?: string | null;
  avatar_url?: string | null;
  workspace_id?: string | null;
};

export type AuthProviderConfig = {
  provider: string;
  auth_disabled: boolean;
  google_enabled: boolean;
  google_client_id?: string | null;
  github_enabled: boolean;
  github_client_id?: string | null;
  supabase_enabled: boolean;
};

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(TOKEN_KEY, token);
    // 7 days expiration for the cookie
    const maxAge = 60 * 60 * 24 * 7;
    document.cookie = `${TOKEN_KEY}=${encodeURIComponent(token)}; path=/; max-age=${maxAge}; SameSite=Lax`;
  } catch {
    // Ignore storage errors in private browsing/sandboxed environments
  }
}

export function clearStoredToken(): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.removeItem(TOKEN_KEY);
    document.cookie = `${TOKEN_KEY}=; path=/; max-age=0; SameSite=Lax`;
  } catch {
    // Ignore
  }
}

export async function loginUser(credentials: {
  email: string;
  password: string;
}): Promise<AuthTokenResponse> {
  const base = apiBase();
  const response = await fetch(`${base}/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(credentials),
    cache: "no-store",
  });

  if (!response.ok) {
    let errCode: string | undefined;
    let errMsg = `HTTP ${response.status}`;
    try {
      const data = await response.json();
      errMsg = data.message || data.detail || errMsg;
      errCode = data.code;
    } catch {
      // Ignored
    }
    throw new ApiError(response.status, errMsg, errCode);
  }

  const data = (await response.json()) as AuthTokenResponse;
  setStoredToken(data.access_token);
  return data;
}

export async function registerUser(payload: {
  email: string;
  password: string;
  name?: string;
}): Promise<AuthTokenResponse> {
  const base = apiBase();
  const response = await fetch(`${base}/auth/register`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
    cache: "no-store",
  });

  if (!response.ok) {
    let errCode: string | undefined;
    let errMsg = `HTTP ${response.status}`;
    try {
      const data = await response.json();
      errMsg = data.message || data.detail || errMsg;
      errCode = data.code;
    } catch {
      // Ignored
    }
    throw new ApiError(response.status, errMsg, errCode);
  }

  const data = (await response.json()) as AuthTokenResponse;
  setStoredToken(data.access_token);
  return data;
}

export async function getCurrentUser(token?: string): Promise<CurrentUserResponse> {
  const activeToken = token ?? getStoredToken();
  const base = apiBase();
  const headers: Record<string, string> = {
    "content-type": "application/json",
  };
  if (activeToken) {
    headers["Authorization"] = `Bearer ${activeToken}`;
  }

  const response = await fetch(`${base}/auth/me`, {
    method: "GET",
    headers,
    cache: "no-store",
  });

  if (!response.ok) {
    let errCode: string | undefined;
    let errMsg = `HTTP ${response.status}`;
    try {
      const data = await response.json();
      errMsg = data.message || data.detail || errMsg;
      errCode = data.code;
    } catch {
      // Ignored
    }
    throw new ApiError(response.status, errMsg, errCode);
  }

  return (await response.json()) as CurrentUserResponse;
}

export async function loginWithSocial(
  payload: SocialAuthRequest
): Promise<AuthTokenResponse> {
  const base = apiBase();
  const response = await fetch(`${base}/auth/social`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
    cache: "no-store",
  });

  if (!response.ok) {
    let errCode: string | undefined;
    let errMsg = `HTTP ${response.status}`;
    try {
      const data = await response.json();
      errMsg = data.message || data.detail || errMsg;
      errCode = data.code;
    } catch {
      // Ignored
    }
    throw new ApiError(response.status, errMsg, errCode);
  }

  const data = (await response.json()) as AuthTokenResponse;
  setStoredToken(data.access_token);
  return data;
}

export async function getAuthConfig(): Promise<AuthProviderConfig> {
  const base = apiBase();
  const response = await fetch(`${base}/auth/config`, {
    method: "GET",
    headers: { "content-type": "application/json" },
    cache: "no-store",
  });

  if (!response.ok) {
    return {
      provider: "local",
      auth_disabled: true,
      google_enabled: false,
      github_enabled: false,
      supabase_enabled: false,
    };
  }

  return (await response.json()) as AuthProviderConfig;
}

export function logoutUser(): void {
  clearStoredToken();
  if (typeof window !== "undefined") {
    window.location.href = "/login";
  }
}
