/**
 * Pluggable Authentication Adapters for enxame.
 *
 * Provides a decoupled identity provider architecture supporting:
 * - "local": Standalone / Home Server mode with direct Google and GitHub OAuth 2.0.
 * - "supabase": Supabase Auth managed identity.
 * - "firebase": Firebase / GCP Identity Platform.
 */

import {
  AuthTokenResponse,
  CurrentUserResponse,
  SocialAuthRequest,
  getCurrentUser,
  loginUser,
  loginWithSocial,
  logoutUser,
  registerUser,
  setStoredToken,
} from "./auth";

export type AuthProviderType = "local" | "supabase" | "firebase";

export interface OAuthUrlOptions {
  clientId?: string;
  redirectUri?: string;
  scope?: string;
  state?: string;
}

export interface AuthAdapter {
  readonly providerName: AuthProviderType;
  login(credentials: { email: string; password: string }): Promise<AuthTokenResponse>;
  register(payload: { email: string; password: string; name?: string }): Promise<AuthTokenResponse>;
  loginWithOAuth(
    provider: "google" | "github",
    options?: OAuthUrlOptions
  ): Promise<void | AuthTokenResponse>;
  handleOAuthCallback?(params: {
    code?: string;
    token?: string;
    provider?: string;
    redirectUri?: string;
  }): Promise<AuthTokenResponse>;
  getCurrentUser(token?: string): Promise<CurrentUserResponse>;
  logout(): Promise<void> | void;
}

export class LocalAuthAdapter implements AuthAdapter {
  readonly providerName: AuthProviderType = "local";

  async login(credentials: { email: string; password: string }): Promise<AuthTokenResponse> {
    return loginUser(credentials);
  }

  async register(payload: {
    email: string;
    password: string;
    name?: string;
  }): Promise<AuthTokenResponse> {
    return registerUser(payload);
  }

  buildOAuthUrl(provider: "google" | "github", options: OAuthUrlOptions): string {
    const redirectUri = options.redirectUri || (typeof window !== "undefined" ? window.location.origin + "/login" : "http://localhost:3000/login");
    const state = options.state || "enxame_oauth";

    if (provider === "google") {
      const clientId = options.clientId || "";
      const scope = encodeURIComponent(options.scope || "openid email profile");
      return `https://accounts.google.com/o/oauth2/v2/auth?client_id=${encodeURIComponent(clientId)}&redirect_uri=${encodeURIComponent(redirectUri)}&response_type=code&scope=${scope}&state=${encodeURIComponent(state)}&access_type=offline&prompt=consent`;
    }

    if (provider === "github") {
      const clientId = options.clientId || "";
      const scope = encodeURIComponent(options.scope || "read:user user:email");
      return `https://github.com/login/oauth/authorize?client_id=${encodeURIComponent(clientId)}&redirect_uri=${encodeURIComponent(redirectUri)}&scope=${scope}&state=${encodeURIComponent(state)}`;
    }

    throw new Error(`Unsupported OAuth provider for LocalAuthAdapter: ${provider}`);
  }

  async loginWithOAuth(
    provider: "google" | "github",
    options: OAuthUrlOptions = {}
  ): Promise<void | AuthTokenResponse> {
    if (options.clientId && typeof window !== "undefined") {
      const url = this.buildOAuthUrl(provider, options);
      window.location.href = url;
      return;
    }
    // Direct social login / fallback
    const res = await loginWithSocial({ provider });
    setStoredToken(res.access_token);
    return res;
  }

  async handleOAuthCallback(params: {
    code?: string;
    token?: string;
    provider?: string;
    redirectUri?: string;
  }): Promise<AuthTokenResponse> {
    const provider = (params.provider as "google" | "github" | "supabase" | "firebase" | "local") || "google";
    const payload: SocialAuthRequest = {
      provider,
      code: params.code,
      token: params.token,
      redirect_uri: params.redirectUri,
    };
    const res = await loginWithSocial(payload);
    setStoredToken(res.access_token);
    return res;
  }

  async getCurrentUser(token?: string): Promise<CurrentUserResponse> {
    return getCurrentUser(token);
  }

  logout(): void {
    logoutUser();
  }
}

export class SupabaseAuthAdapter implements AuthAdapter {
  readonly providerName: AuthProviderType = "supabase";
  private supabaseUrl?: string;
  private supabaseAnonKey?: string;

  constructor(config?: { supabaseUrl?: string; supabaseAnonKey?: string }) {
    this.supabaseUrl =
      config?.supabaseUrl || process.env.NEXT_PUBLIC_SUPABASE_URL;
    this.supabaseAnonKey =
      config?.supabaseAnonKey || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  }

  async login(credentials: { email: string; password: string }): Promise<AuthTokenResponse> {
    return loginUser(credentials);
  }

  async register(payload: {
    email: string;
    password: string;
    name?: string;
  }): Promise<AuthTokenResponse> {
    return registerUser(payload);
  }

  async loginWithOAuth(
    provider: "google" | "github",
    options: OAuthUrlOptions = {}
  ): Promise<void | AuthTokenResponse> {
    if (this.supabaseUrl && typeof window !== "undefined") {
      const redirectUri = options.redirectUri || window.location.origin + "/login";
      const authUrl = `${this.supabaseUrl}/auth/v1/authorize?provider=${provider}&redirect_to=${encodeURIComponent(redirectUri)}`;
      window.location.href = authUrl;
      return;
    }
    return loginWithSocial({ provider });
  }

  async handleOAuthCallback(params: {
    code?: string;
    token?: string;
    provider?: string;
    redirectUri?: string;
  }): Promise<AuthTokenResponse> {
    const res = await loginWithSocial({
      provider: "supabase",
      token: params.token,
      code: params.code,
      redirect_uri: params.redirectUri,
    });
    setStoredToken(res.access_token);
    return res;
  }

  async getCurrentUser(token?: string): Promise<CurrentUserResponse> {
    return getCurrentUser(token);
  }

  logout(): void {
    logoutUser();
  }
}

export class FirebaseAuthAdapter implements AuthAdapter {
  readonly providerName: AuthProviderType = "firebase";

  async login(credentials: { email: string; password: string }): Promise<AuthTokenResponse> {
    return loginUser(credentials);
  }

  async register(payload: {
    email: string;
    password: string;
    name?: string;
  }): Promise<AuthTokenResponse> {
    return registerUser(payload);
  }

  async loginWithOAuth(
    provider: "google" | "github" = "google"
  ): Promise<void | AuthTokenResponse> {
    return loginWithSocial({ provider: provider === "github" ? "github" : "firebase" });
  }

  async handleOAuthCallback(params: {
    code?: string;
    token?: string;
    provider?: string;
  }): Promise<AuthTokenResponse> {
    const res = await loginWithSocial({
      provider: "firebase",
      token: params.token,
    });
    setStoredToken(res.access_token);
    return res;
  }

  async getCurrentUser(token?: string): Promise<CurrentUserResponse> {
    return getCurrentUser(token);
  }

  logout(): void {
    logoutUser();
  }
}

let activeAdapter: AuthAdapter | null = null;

export function resetActiveAdapter(): void {
  activeAdapter = null;
}

export function getAuthAdapter(forceNew = false): AuthAdapter {
  if (activeAdapter && !forceNew) return activeAdapter;

  const configuredProvider = (
    process.env.NEXT_PUBLIC_AUTH_PROVIDER || "local"
  ).toLowerCase() as AuthProviderType;

  switch (configuredProvider) {
    case "supabase":
      activeAdapter = new SupabaseAuthAdapter();
      break;
    case "firebase":
      activeAdapter = new FirebaseAuthAdapter();
      break;
    case "local":
    default:
      activeAdapter = new LocalAuthAdapter();
      break;
  }

  return activeAdapter;
}
