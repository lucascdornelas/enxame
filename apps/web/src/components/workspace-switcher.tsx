"use client";

import {
  Building2Icon,
  CheckIcon,
  ChevronsUpDownIcon,
  Loader2Icon,
  PlusIcon,
} from "lucide-react";
import { useEffect, useState } from "react";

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
import { api, type Workspace } from "@/lib/api";
import {
  isValidWorkspaceSlug,
  setWorkspaceCookie,
  slugifyWorkspaceName,
} from "@/lib/workspaces";

export function WorkspaceSwitcher() {
  const { t } = useI18n();

  const [current, setCurrent] = useState<Workspace | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [loading, setLoading] = useState(true);

  const [dialogOpen, setDialogOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [newSlug, setNewSlug] = useState("");
  const [slugManuallyEdited, setSlugManuallyEdited] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([
      api.getCurrentWorkspace().catch(() => null),
      api.listWorkspaces().catch(() => []),
    ]).then(([currentWs, list]) => {
      if (!active) return;
      setCurrent(currentWs);
      setWorkspaces(list);
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, []);

  function handleSelect(ws: Workspace) {
    if (ws.id === current?.id) {
      setDialogOpen(false);
      return;
    }
    setWorkspaceCookie(ws.id);
    window.location.reload();
  }

  function handleNameChange(val: string) {
    setNewName(val);
    if (!slugManuallyEdited) {
      setNewSlug(slugifyWorkspaceName(val));
    }
  }

  function handleSlugChange(val: string) {
    setNewSlug(val);
    setSlugManuallyEdited(true);
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!newName.trim()) {
      setError(t("error.field.required", { field: t("workspace.name") }));
      return;
    }
    if (!isValidWorkspaceSlug(newSlug)) {
      setError("Slug must be lowercase alphanumeric with hyphens (e.g. 'my-workspace')");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const created = await api.createWorkspace({
        name: newName.trim(),
        slug: newSlug.trim(),
      });
      setWorkspaceCookie(created.id);
      window.location.reload();
    } catch (err: unknown) {
      const message =
        typeof err === "object" && err !== null && "detail" in err
          ? String((err as { detail: unknown }).detail)
          : err instanceof Error
            ? err.message
            : "Failed to create workspace";
      setError(message);
      setSubmitting(false);
    }
  }

  const displayName = current?.name || (loading ? "..." : "default");
  const displaySlug = current?.slug || "default";

  return (
    <>
      <button
        type="button"
        onClick={() => setDialogOpen(true)}
        className="flex w-full items-center justify-between gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-left transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex size-6 shrink-0 items-center justify-center rounded bg-primary/10 text-primary">
            <Building2Icon className="size-3.5" />
          </div>
          <div className="min-w-0 truncate">
            <p className="truncate text-xs font-semibold text-foreground leading-tight">
              {displayName}
            </p>
            <p className="truncate font-mono text-[0.68rem] text-muted-foreground leading-tight">
              {displaySlug}
            </p>
          </div>
        </div>
        <ChevronsUpDownIcon className="size-3.5 shrink-0 text-muted-foreground" />
      </button>

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent size="lg">
          <DialogHeader>
            <DialogTitle>{t("workspace.switch")}</DialogTitle>
            <DialogDescription>{t("workspace.createDesc")}</DialogDescription>
          </DialogHeader>

          {!creating ? (
            <div className="space-y-4">
              <div className="max-h-64 space-y-1 overflow-y-auto pr-1">
                {workspaces.map((ws) => {
                  const isSelected = ws.id === current?.id;
                  return (
                    <button
                      key={ws.id}
                      type="button"
                      onClick={() => handleSelect(ws)}
                      className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition-colors hover:bg-muted"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-foreground">{ws.name}</span>
                          {isSelected && (
                            <Badge variant="outline" className="text-[0.65rem] py-0">
                              {t("workspace.active")}
                            </Badge>
                          )}
                        </div>
                        <p className="font-mono text-xs text-muted-foreground">{ws.slug}</p>
                      </div>
                      {isSelected && <CheckIcon className="size-4 text-primary shrink-0" />}
                    </button>
                  );
                })}
              </div>

              <div className="pt-2 border-t border-border/50">
                <Button
                  variant="outline"
                  size="sm"
                  className="w-full gap-2"
                  onClick={() => {
                    setCreating(true);
                    setError(null);
                  }}
                >
                  <PlusIcon className="size-3.5" />
                  {t("workspace.create")}
                </Button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleCreate} className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="ws-name">{t("workspace.name")}</Label>
                <Input
                  id="ws-name"
                  placeholder="Acme Corp"
                  value={newName}
                  onChange={(e) => handleNameChange(e.target.value)}
                  disabled={submitting}
                  autoFocus
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="ws-slug">{t("workspace.slug")}</Label>
                <Input
                  id="ws-slug"
                  placeholder="acme-corp"
                  value={newSlug}
                  onChange={(e) => handleSlugChange(e.target.value)}
                  disabled={submitting}
                  className="font-mono text-xs"
                />
              </div>

              {error && <p className="text-xs text-destructive">{error}</p>}

              <DialogFooter className="gap-2 sm:justify-end">
                <Button
                  type="button"
                  variant="ghost"
                  disabled={submitting}
                  onClick={() => {
                    setCreating(false);
                    setError(null);
                  }}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={submitting} className="gap-2">
                  {submitting && <Loader2Icon className="size-3.5 animate-spin" />}
                  {submitting ? t("workspace.creating") : t("workspace.create")}
                </Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
