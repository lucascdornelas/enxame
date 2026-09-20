"use client";

import {
  AlertCircleIcon,
  CheckCircle2Icon,
  FolderPlusIcon,
  LayersIcon,
  Loader2Icon,
  SparklesIcon,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useI18n } from "@/i18n/context";
import { api } from "@/lib/api";
import { extractVariablesFromYaml } from "@/lib/architect";
import {
  isValidWorkspaceSlug,
  setWorkspaceCookie,
  slugifyWorkspaceName,
} from "@/lib/workspaces";

export interface ProvisionSolutionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  draftYaml: string;
}

export function ProvisionSolutionDialog({
  open,
  onOpenChange,
  draftYaml,
}: ProvisionSolutionDialogProps) {
  const { t } = useI18n();
  const router = useRouter();

  const [destination, setDestination] = useState<"current" | "new">("current");
  const [newWorkspaceName, setNewWorkspaceName] = useState("");
  const [newWorkspaceSlug, setNewWorkspaceSlug] = useState("");
  const [slugManuallyEdited, setSlugManuallyEdited] = useState(false);

  const detectedVariables = useMemo(
    () => extractVariablesFromYaml(draftYaml || ""),
    [draftYaml],
  );

  const [variableValues, setVariableValues] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const v of extractVariablesFromYaml(draftYaml || "")) {
      if (v.default !== undefined) {
        initial[v.name] = v.default;
      }
    }
    return initial;
  });

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  const handleNameChange = (val: string) => {
    setNewWorkspaceName(val);
    if (!slugManuallyEdited) {
      setNewWorkspaceSlug(slugifyWorkspaceName(val));
    }
  };

  const handleSlugChange = (val: string) => {
    setNewWorkspaceSlug(val);
    setSlugManuallyEdited(true);
  };

  const handleReset = () => {
    setDestination("current");
    setNewWorkspaceName("");
    setNewWorkspaceSlug("");
    setSlugManuallyEdited(false);
    setError(null);
    setSuccess(false);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    // Validation
    if (destination === "new") {
      if (!newWorkspaceName.trim()) {
        setError(t("error.field.required", { field: t("architect.provision.newWorkspaceName") }));
        return;
      }
      if (!isValidWorkspaceSlug(newWorkspaceSlug)) {
        setError("Slug must be lowercase alphanumeric with hyphens (e.g. 'my-solution')");
        return;
      }
    }

    for (const v of detectedVariables) {
      if (v.required && !variableValues[v.name]?.trim()) {
        setError(t("architect.provision.missingRequired"));
        return;
      }
    }

    setSubmitting(true);

    try {
      if (destination === "new") {
        const createdWs = await api.createWorkspace({
          name: newWorkspaceName.trim(),
          slug: newWorkspaceSlug.trim(),
        });
        await api.importBlueprint(
          {
            yaml: draftYaml,
            variable_values: variableValues,
          },
          createdWs.id,
        );
        setWorkspaceCookie(createdWs.id);
      } else {
        await api.importBlueprint({
          yaml: draftYaml,
          variable_values: variableValues,
        });
      }

      setSuccess(true);
      setTimeout(() => {
        onOpenChange(false);
        if (typeof window !== "undefined") {
          window.location.href = "/topology";
        } else {
          router.push("/topology");
        }
      }, 1200);
    } catch (err: unknown) {
      const message =
        typeof err === "object" && err !== null && "detail" in err
          ? String((err as { detail: unknown }).detail)
          : err instanceof Error
            ? err.message
            : t("architect.provision.error");
      setError(message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        onOpenChange(next);
        if (!next) handleReset();
      }}
    >
      <DialogContent size="lg" className="max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <div className="flex size-7 items-center justify-center rounded bg-primary/10 text-primary">
              <SparklesIcon className="size-4" />
            </div>
            <DialogTitle>{t("architect.provision.title")}</DialogTitle>
          </div>
          <DialogDescription>{t("architect.provision.desc")}</DialogDescription>
        </DialogHeader>

        {error && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md bg-destructive/10 p-3 text-xs text-destructive"
          >
            <AlertCircleIcon className="mt-0.5 size-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {success && (
          <div
            role="status"
            className="flex items-center gap-2 rounded-md bg-green-500/10 p-3 text-xs text-green-700 dark:text-green-400"
          >
            <CheckCircle2Icon className="size-4 shrink-0" />
            <span>{t("architect.provision.success")}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-5 py-1">
          {/* Destination Selection */}
          <div className="space-y-2">
            <Label className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              {t("architect.provision.destination")}
            </Label>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <button
                type="button"
                onClick={() => setDestination("current")}
                className={`flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition-all ${
                  destination === "current"
                    ? "border-primary bg-primary/5 text-foreground ring-1 ring-primary"
                    : "border-border/70 bg-card hover:bg-muted/40 text-muted-foreground"
                }`}
              >
                <div className="flex items-center gap-2">
                  <LayersIcon className="size-4 text-primary" />
                  <span className="text-xs font-semibold text-foreground">
                    {t("architect.provision.applyCurrent")}
                  </span>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  {t("architect.provision.applyCurrentDesc")}
                </p>
              </button>

              <button
                type="button"
                onClick={() => setDestination("new")}
                className={`flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition-all ${
                  destination === "new"
                    ? "border-primary bg-primary/5 text-foreground ring-1 ring-primary"
                    : "border-border/70 bg-card hover:bg-muted/40 text-muted-foreground"
                }`}
              >
                <div className="flex items-center gap-2">
                  <FolderPlusIcon className="size-4 text-primary" />
                  <span className="text-xs font-semibold text-foreground">
                    {t("architect.provision.applyNew")}
                  </span>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  {t("architect.provision.applyNewDesc")}
                </p>
              </button>
            </div>
          </div>

          {/* New Workspace Fields */}
          {destination === "new" && (
            <div className="space-y-3 rounded-lg border border-dashed bg-muted/20 p-3.5">
              <div className="space-y-1.5">
                <Label htmlFor="new-ws-name" className="text-xs font-medium">
                  {t("architect.provision.newWorkspaceName")}
                </Label>
                <Input
                  id="new-ws-name"
                  placeholder="Ex: Suporte VIP"
                  value={newWorkspaceName}
                  onChange={(e) => handleNameChange(e.target.value)}
                  disabled={submitting}
                  className="h-8 text-xs"
                  autoFocus
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="new-ws-slug" className="text-xs font-medium">
                  {t("architect.provision.newWorkspaceSlug")}
                </Label>
                <Input
                  id="new-ws-slug"
                  placeholder="suporte-vip"
                  value={newWorkspaceSlug}
                  onChange={(e) => handleSlugChange(e.target.value)}
                  disabled={submitting}
                  className="h-8 font-mono text-xs"
                />
              </div>
            </div>
          )}

          {/* Variables and Credentials */}
          <div className="space-y-2.5">
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                {t("architect.provision.variablesTitle")}
              </h4>
              <p className="text-[11px] text-muted-foreground">
                {t("architect.provision.variablesDesc")}
              </p>
            </div>

            {detectedVariables.length === 0 ? (
              <p className="rounded-lg border border-dashed p-3 text-center text-xs text-muted-foreground">
                {t("architect.provision.noVariables")}
              </p>
            ) : (
              <div className="space-y-3">
                {detectedVariables.map((v) => (
                  <div key={v.name} className="space-y-1">
                    <div className="flex items-center gap-1.5">
                      <Label
                        htmlFor={`var-${v.name}`}
                        className="font-mono text-xs font-semibold"
                      >
                        {v.name}
                      </Label>
                      {v.required && (
                        <Badge variant="destructive" className="h-4 px-1 text-[10px]">
                          {t("topology.importDialog.required")}
                        </Badge>
                      )}
                      {v.secret && (
                        <Badge variant="secondary" className="h-4 px-1 text-[10px]">
                          {t("topology.importDialog.secret")}
                        </Badge>
                      )}
                    </div>
                    {v.description && (
                      <p className="text-[11px] text-muted-foreground">{v.description}</p>
                    )}
                    <Input
                      id={`var-${v.name}`}
                      type={v.secret ? "password" : "text"}
                      placeholder={v.default ? `Default: ${v.default}` : undefined}
                      value={variableValues[v.name] ?? ""}
                      onChange={(e) =>
                        setVariableValues({
                          ...variableValues,
                          [v.name]: e.target.value,
                        })
                      }
                      disabled={submitting}
                      className="h-8 text-xs"
                    />
                  </div>
                ))}
              </div>
            )}
          </div>

          <DialogFooter className="gap-2 sm:gap-0 pt-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={submitting}
              onClick={() => onOpenChange(false)}
            >
              {t("templates.close")}
            </Button>
            <Button type="submit" size="sm" disabled={submitting} className="gap-1.5">
              {submitting ? (
                <>
                  <Loader2Icon className="size-3.5 animate-spin" />
                  <span>{t("architect.provision.submitting")}</span>
                </>
              ) : (
                <>
                  <SparklesIcon className="size-3.5" />
                  <span>{t("architect.provision.submit")}</span>
                </>
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
