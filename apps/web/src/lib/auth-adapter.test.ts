import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import {
  LocalAuthAdapter,
  SupabaseAuthAdapter,
  FirebaseAuthAdapter,
  getAuthAdapter,
  resetActiveAdapter,
} from "./auth-adapter";
import { getStoredToken } from "./auth";

describe("AuthAdapter architecture", () => {
  const originalEnv = process.env;
  let mockStorage: Record<string, string>;
  let mockCookie: string;

  beforeEach(() => {
    mockStorage = {};
    mockCookie = "";

    const localStorageMock = {
      getItem: vi.fn((key: string) => mockStorage[key] ?? null),
      setItem: vi.fn((key: string, value: string) => {
        mockStorage[key] = value;
      }),
      removeItem: vi.fn((key: string) => {
        delete mockStorage[key];
      }),
      clear: vi.fn(() => {
        mockStorage = {};
      }),
    };

    const documentMock = {
      get cookie() {
        return mockCookie;
      },
      set cookie(val: string) {
        mockCookie = val;
      },
    };

    vi.stubGlobal("window", {
      location: {
        origin: "http://localhost:3000",
        href: "",
      },
    });
    vi.stubGlobal("localStorage", localStorageMock);
    vi.stubGlobal("document", documentMock);

    resetActiveAdapter();
    process.env = { ...originalEnv };
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    process.env = originalEnv;
    vi.restoreAllMocks();
  });

  describe("getAuthAdapter factory", () => {
    it("returns LocalAuthAdapter by default", () => {
      delete process.env.NEXT_PUBLIC_AUTH_PROVIDER;
      resetActiveAdapter();
      const adapter = getAuthAdapter(true);
      expect(adapter.providerName).toBe("local");
      expect(adapter).toBeInstanceOf(LocalAuthAdapter);
    });

    it("returns SupabaseAuthAdapter when configured", () => {
      process.env.NEXT_PUBLIC_AUTH_PROVIDER = "supabase";
      resetActiveAdapter();
      const adapter = getAuthAdapter(true);
      expect(adapter.providerName).toBe("supabase");
      expect(adapter).toBeInstanceOf(SupabaseAuthAdapter);
    });

    it("returns FirebaseAuthAdapter when configured", () => {
      process.env.NEXT_PUBLIC_AUTH_PROVIDER = "firebase";
      resetActiveAdapter();
      const adapter = getAuthAdapter(true);
      expect(adapter.providerName).toBe("firebase");
      expect(adapter).toBeInstanceOf(FirebaseAuthAdapter);
    });
  });

  describe("LocalAuthAdapter", () => {
    it("handles OAuth callback by calling /auth/social and storing token", async () => {
      const adapter = new LocalAuthAdapter();
      const mockFetch = vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          access_token: "social-access-jwt",
          token_type: "bearer",
          user: {
            id: "user-123",
            email: "social@example.com",
            name: "Social User",
            avatar_url: "https://example.com/avatar.jpg",
            created_at: new Date().toISOString(),
          },
        }),
      });
      global.fetch = mockFetch;

      const result = await adapter.handleOAuthCallback({
        provider: "google",
        code: "oauth-auth-code-123",
        redirectUri: "http://localhost:3000/login",
      });

      expect(mockFetch).toHaveBeenCalledWith(
        expect.stringContaining("/auth/social"),
        expect.objectContaining({
          method: "POST",
          headers: expect.objectContaining({ "content-type": "application/json" }),
          body: JSON.stringify({
            provider: "google",
            code: "oauth-auth-code-123",
            token: undefined,
            redirect_uri: "http://localhost:3000/login",
          }),
        })
      );
      expect(result.access_token).toBe("social-access-jwt");
      expect(getStoredToken()).toBe("social-access-jwt");
    });

    it("generates Google OAuth authorize URL when clientId provided", async () => {
      const adapter = new LocalAuthAdapter();
      const authUrl = adapter.buildOAuthUrl("google", {
        clientId: "google-client-123",
        redirectUri: "http://localhost:3000/login",
      });

      expect(authUrl).toContain("accounts.google.com");
      expect(authUrl).toContain("client_id=google-client-123");
      expect(authUrl).toContain("redirect_uri=http%3A%2F%2Flocalhost%3A3000%2Flogin");
    });

    it("generates GitHub OAuth authorize URL when clientId provided", async () => {
      const adapter = new LocalAuthAdapter();
      const authUrl = adapter.buildOAuthUrl("github", {
        clientId: "gh-client-abc",
        redirectUri: "http://localhost:3000/login",
      });

      expect(authUrl).toContain("github.com/login/oauth/authorize");
      expect(authUrl).toContain("client_id=gh-client-abc");
    });
  });

  describe("SupabaseAuthAdapter", () => {
    it("exchanges Supabase session token with backend /auth/social", async () => {
      const adapter = new SupabaseAuthAdapter({
        supabaseUrl: "https://test.supabase.co",
        supabaseAnonKey: "anon-key-123",
      });

      const mockFetch = vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          access_token: "backend-session-jwt",
          token_type: "bearer",
          user: {
            id: "sub-user-999",
            email: "supabase@example.com",
            name: "Supabase User",
            created_at: new Date().toISOString(),
          },
        }),
      });
      global.fetch = mockFetch;

      const result = await adapter.handleOAuthCallback({
        provider: "supabase",
        token: "supabase-id-token-abc",
      });

      expect(mockFetch).toHaveBeenCalledWith(
        expect.stringContaining("/auth/social"),
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            provider: "supabase",
            token: "supabase-id-token-abc",
            code: undefined,
            redirect_uri: undefined,
          }),
        })
      );
      expect(result.access_token).toBe("backend-session-jwt");
    });
  });
});
