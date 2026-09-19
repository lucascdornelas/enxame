"use client";

import * as React from "react";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useI18n } from "@/i18n/context";
import { AuthProviderConfig, getAuthConfig } from "@/lib/auth";
import { getAuthAdapter } from "@/lib/auth-adapter";

export default function LoginPage() {
  const { t } = useI18n();
  const router = useRouter();

  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [oauthLoading, setOauthLoading] = useState<string | null>(null);
  const [authConfig, setAuthConfig] = useState<AuthProviderConfig | null>(null);

  const authAdapter = getAuthAdapter();

  useEffect(() => {
    let ignore = false;

    getAuthConfig()
      .then((cfg) => {
        if (!ignore) setAuthConfig(cfg);
      })
      .catch(() => {});

    // Check for OAuth callback parameters in URL
    const handleUrlCallback = async () => {
      if (typeof window === "undefined") return;
      const urlParams = new URLSearchParams(window.location.search);
      const code = urlParams.get("code");
      const token = urlParams.get("token") || urlParams.get("access_token");
      const provider = urlParams.get("provider") || (code?.startsWith("gh") ? "github" : "google");

      if (!code && !token) return;

      setOauthLoading(provider);
      setLoading(true);
      setError(null);
      setSuccess(t("auth.oauthProcessing"));

      try {
        await authAdapter.handleOAuthCallback?.({
          code: code || undefined,
          token: token || undefined,
          provider,
          redirectUri: window.location.origin + "/login",
        });
        if (!ignore) {
          setSuccess(t("auth.successLogin"));
          setTimeout(() => {
            router.push("/");
            router.refresh();
          }, 500);
        }
      } catch (err) {
        if (!ignore) {
          setError(err instanceof Error ? err.message : t("auth.oauthError"));
          setSuccess(null);
        }
      } finally {
        if (!ignore) {
          setLoading(false);
          setOauthLoading(null);
        }
      }
    };

    handleUrlCallback();

    return () => {
      ignore = true;
    };
  }, [authAdapter, router, t]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    setLoading(true);

    try {
      if (mode === "login") {
        await authAdapter.login({ email, password });
        setSuccess(t("auth.successLogin"));
      } else {
        await authAdapter.register({ email, password, name: name.trim() || undefined });
        setSuccess(t("auth.successRegister"));
      }
      setTimeout(() => {
        router.push("/");
        router.refresh();
      }, 500);
    } catch (err: unknown) {
      if (err instanceof Error) {
        setError(err.message);
      } else {
        setError(String(err));
      }
    } finally {
      setLoading(false);
    }
  }

  async function handleSocialLogin(provider: "google" | "github") {
    setError(null);
    setSuccess(null);
    setOauthLoading(provider);
    setLoading(true);

    try {
      const clientId =
        provider === "google"
          ? authConfig?.google_client_id || undefined
          : authConfig?.github_client_id || undefined;

      const result = await authAdapter.loginWithOAuth(provider, {
        clientId,
        redirectUri: typeof window !== "undefined" ? window.location.origin + "/login" : undefined,
      });

      if (result && "access_token" in result) {
        setSuccess(t("auth.successLogin"));
        setTimeout(() => {
          router.push("/");
          router.refresh();
        }, 500);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t("auth.oauthError"));
    } finally {
      setLoading(false);
      setOauthLoading(null);
    }
  }

  function toggleMode() {
    setError(null);
    setSuccess(null);
    setMode((prev) => (prev === "login" ? "register" : "login"));
  }

  return (
    <div className="flex min-h-[calc(100vh-4rem)] items-center justify-center p-4">
      <Card className="w-full max-w-md shadow-lg">
        <CardHeader>
          <CardTitle className="text-2xl font-bold tracking-tight">
            {mode === "login" ? t("auth.loginTitle") : t("auth.registerTitle")}
          </CardTitle>
          <CardDescription>
            {mode === "login" ? t("auth.loginDesc") : t("auth.registerDesc")}
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {error && (
            <div className="rounded-md bg-destructive/10 p-3 text-sm font-medium text-destructive">
              {error}
            </div>
          )}

          {success && (
            <div className="rounded-md bg-emerald-500/10 p-3 text-sm font-medium text-emerald-600 dark:text-emerald-400">
              {success}
            </div>
          )}

          {/* Social login buttons */}
          <div className="grid grid-cols-2 gap-3">
            <Button
              type="button"
              variant="outline"
              className="w-full font-medium"
              disabled={loading}
              onClick={() => handleSocialLogin("google")}
            >
              <svg className="mr-2 h-4 w-4" viewBox="0 0 24 24">
                <path
                  fill="#4285F4"
                  d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                />
                <path
                  fill="#34A853"
                  d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                />
                <path
                  fill="#FBBC05"
                  d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
                />
                <path
                  fill="#EA4335"
                  d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
                />
              </svg>
              {oauthLoading === "google" ? "..." : t("auth.googleLogin")}
            </Button>

            <Button
              type="button"
              variant="outline"
              className="w-full font-medium"
              disabled={loading}
              onClick={() => handleSocialLogin("github")}
            >
              <svg className="mr-2 h-4 w-4 fill-current" viewBox="0 0 24 24">
                <path
                  fillRule="evenodd"
                  clipRule="evenodd"
                  d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.53 1.032 1.53 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z"
                />
              </svg>
              {oauthLoading === "github" ? "..." : t("auth.githubLogin")}
            </Button>
          </div>

          <div className="relative flex items-center justify-center text-xs uppercase">
            <span className="w-full border-t" />
            <span className="bg-card px-2 text-muted-foreground whitespace-nowrap">
              {t("auth.orDivider")}
            </span>
            <span className="w-full border-t" />
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode === "register" && (
              <div className="space-y-2">
                <Label htmlFor="name">{t("auth.name")}</Label>
                <Input
                  id="name"
                  type="text"
                  placeholder="Ada Lovelace"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  disabled={loading}
                  autoComplete="name"
                />
              </div>
            )}

            <div className="space-y-2">
              <Label htmlFor="email">{t("auth.email")}</Label>
              <Input
                id="email"
                type="email"
                required
                placeholder="operator@enxame.ai"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={loading}
                autoComplete="email"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="password">{t("auth.password")}</Label>
              <Input
                id="password"
                type="password"
                required
                placeholder="••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={loading}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                minLength={6}
              />
            </div>

            <div className="pt-2">
              <Button type="submit" className="w-full" disabled={loading}>
                {loading && !oauthLoading
                  ? t("auth.submitting")
                  : mode === "login"
                  ? t("auth.loginAction")
                  : t("auth.registerAction")}
              </Button>
            </div>
          </form>
        </CardContent>

        <CardFooter>
          <Button
            type="button"
            variant="ghost"
            className="w-full text-xs text-muted-foreground hover:text-foreground"
            onClick={toggleMode}
            disabled={loading}
          >
            {mode === "login" ? t("auth.noAccount") : t("auth.haveAccount")}
          </Button>
        </CardFooter>
      </Card>
    </div>
  );
}
