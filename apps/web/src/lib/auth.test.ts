import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  clearStoredToken,
  getAuthConfig,
  getCurrentUser,
  getStoredToken,
  loginUser,
  loginWithSocial,
  registerUser,
  setStoredToken,
} from "./auth";

describe("client auth session management", () => {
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

    vi.stubGlobal("window", {});
    vi.stubGlobal("localStorage", localStorageMock);
    vi.stubGlobal("document", documentMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("stores and retrieves the JWT token from localStorage and cookie", () => {
    expect(getStoredToken()).toBeNull();

    setStoredToken("jwt-test-token-123");
    expect(getStoredToken()).toBe("jwt-test-token-123");
    expect(localStorage.getItem("enxame_token")).toBe("jwt-test-token-123");

    clearStoredToken();
    expect(getStoredToken()).toBeNull();
    expect(localStorage.getItem("enxame_token")).toBeNull();
  });

  it("loginUser makes POST /api/auth/login and stores token", async () => {
    const mockResponse = {
      access_token: "token-abc-123",
      token_type: "bearer",
      user: {
        id: "00000000-0000-0000-0000-000000000001",
        email: "test@enxame.ai",
        name: "Test User",
        created_at: new Date().toISOString(),
      },
    };

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => mockResponse,
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await loginUser({
      email: "test@enxame.ai",
      password: "Password123!",
    });

    expect(result.access_token).toBe("token-abc-123");
    expect(getStoredToken()).toBe("token-abc-123");
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/auth/login"),
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ email: "test@enxame.ai", password: "Password123!" }),
      })
    );
  });

  it("registerUser makes POST /api/auth/register and stores token", async () => {
    const mockResponse = {
      access_token: "new-token-456",
      token_type: "bearer",
      user: {
        id: "00000000-0000-0000-0000-000000000002",
        email: "new@enxame.ai",
        name: "New User",
        created_at: new Date().toISOString(),
      },
    };

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => mockResponse,
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await registerUser({
      email: "new@enxame.ai",
      password: "NewPassword123!",
      name: "New User",
    });

    expect(result.access_token).toBe("new-token-456");
    expect(getStoredToken()).toBe("new-token-456");
  });

  it("getCurrentUser makes GET /api/auth/me with Authorization header", async () => {
    setStoredToken("valid-token-789");

    const mockUser = {
      id: "00000000-0000-0000-0000-000000000001",
      email: "me@enxame.ai",
      active_workspace_id: "00000000-0000-0000-0000-000000000001",
      active_role: "admin",
      memberships: [],
      created_at: new Date().toISOString(),
    };

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => mockUser,
    });
    vi.stubGlobal("fetch", fetchMock);

    const user = await getCurrentUser();
    expect(user.email).toBe("me@enxame.ai");
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/auth/me"),
      expect.objectContaining({
        headers: expect.objectContaining({
          Authorization: "Bearer valid-token-789",
        }),
      })
    );
  });

  it("loginWithSocial makes POST /api/auth/social and stores token", async () => {
    const mockResponse = {
      access_token: "social-token-999",
      token_type: "bearer",
      user: {
        id: "00000000-0000-0000-0000-000000000003",
        email: "social@enxame.ai",
        name: "Social User",
        avatar_url: "https://avatar.example.com/user.png",
        created_at: new Date().toISOString(),
      },
    };

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => mockResponse,
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await loginWithSocial({
      provider: "google",
      code: "google-code-123",
    });

    expect(result.access_token).toBe("social-token-999");
    expect(getStoredToken()).toBe("social-token-999");
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/auth/social"),
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          provider: "google",
          code: "google-code-123",
        }),
      })
    );
  });

  it("getAuthConfig makes GET /api/auth/config", async () => {
    const mockConfig = {
      provider: "local",
      auth_disabled: false,
      google_enabled: true,
      google_client_id: "google-id.apps.googleusercontent.com",
      github_enabled: true,
      github_client_id: "gh-client-id",
      supabase_enabled: false,
    };

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => mockConfig,
    });
    vi.stubGlobal("fetch", fetchMock);

    const config = await getAuthConfig();
    expect(config.google_enabled).toBe(true);
    expect(config.google_client_id).toBe("google-id.apps.googleusercontent.com");
    expect(config.github_enabled).toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/auth/config"),
      expect.objectContaining({
        method: "GET",
      })
    );
  });
});
