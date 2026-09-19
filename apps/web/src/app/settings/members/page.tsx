"use client";

import {
  AlertCircleIcon,
  CheckCircle2Icon,
  Loader2Icon,
  ShieldCheckIcon,
  Trash2Icon,
  UserPlusIcon,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useI18n } from "@/i18n/context";
import {
  api,
  type Workspace,
  type WorkspaceMember,
  type WorkspaceRole,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import { useCurrentMember } from "@/lib/use-current-member";

const ROLE_COLORS: Record<WorkspaceRole, string> = {
  admin: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20",
  builder: "bg-blue-500/10 text-blue-700 dark:text-blue-400 border-blue-500/20",
  operator: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/20",
  viewer: "bg-zinc-500/10 text-zinc-700 dark:text-zinc-400 border-zinc-500/20",
};

export default function WorkspaceMembersPage() {
  const { t } = useI18n();
  const { canManageMembers, user: currentUser } = useCurrentMember();

  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Invite modal state
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<WorkspaceRole>("builder");
  const [inviting, setInviting] = useState(false);
  const [inviteError, setInviteError] = useState<string | null>(null);

  // Removal state
  const [removingMember, setRemovingMember] = useState<WorkspaceMember | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);

  // Role update state
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const ws = await api.getCurrentWorkspace();
      setWorkspace(ws);
      const items = await api.listWorkspaceMembers(ws.id);
      setMembers(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load workspace members");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Flash message timeout
  useEffect(() => {
    if (!successMessage) return;
    const timer = setTimeout(() => setSuccessMessage(null), 4000);
    return () => clearTimeout(timer);
  }, [successMessage]);

  const adminCount = members.filter((m) => m.role === "admin").length;

  async function handleInvite(e: React.FormEvent) {
    e.preventDefault();
    if (!workspace) return;
    const cleanEmail = inviteEmail.trim().toLowerCase();
    if (!cleanEmail || !cleanEmail.includes("@")) {
      setInviteError("Please provide a valid email address");
      return;
    }

    setInviting(true);
    setInviteError(null);
    try {
      const created = await api.inviteWorkspaceMember(workspace.id, {
        email: cleanEmail,
        role: inviteRole,
      });
      setMembers((prev) => [...prev, created]);
      setInviteOpen(false);
      setInviteEmail("");
      setInviteRole("builder");
      setSuccessMessage(t("members.inviteSuccess"));
    } catch (err: unknown) {
      const msg =
        typeof err === "object" && err !== null && "message" in err
          ? String((err as { message: unknown }).message)
          : err instanceof Error
            ? err.message
            : "Failed to invite member";
      setInviteError(msg);
    } finally {
      setInviting(false);
    }
  }

  async function handleRoleChange(member: WorkspaceMember, newRole: WorkspaceRole) {
    if (!workspace || member.role === newRole) return;
    if (member.role === "admin" && newRole !== "admin" && adminCount <= 1) {
      setError(t("members.cannotRemoveLastAdmin"));
      return;
    }

    setUpdatingId(member.id);
    setError(null);
    try {
      const updated = await api.updateWorkspaceMemberRole(workspace.id, member.id, newRole);
      setMembers((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      setSuccessMessage(t("members.updateSuccess"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update role");
    } finally {
      setUpdatingId(null);
    }
  }

  async function handleRemoveConfirm() {
    if (!workspace || !removingMember) return;
    if (removingMember.role === "admin" && adminCount <= 1) {
      setRemoveError(t("members.cannotRemoveLastAdmin"));
      return;
    }

    setRemoving(true);
    setRemoveError(null);
    try {
      await api.deleteWorkspaceMember(workspace.id, removingMember.id);
      setMembers((prev) => prev.filter((m) => m.id !== removingMember.id));
      setRemovingMember(null);
      setSuccessMessage(t("members.removeSuccess"));
    } catch (err) {
      setRemoveError(err instanceof Error ? err.message : "Failed to remove member");
    } finally {
      setRemoving(false);
    }
  }

  return (
    <div className="container max-w-5xl py-8 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            {t("members.title")}
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            {t("members.subtitle")}
          </p>
        </div>

        {canManageMembers && (
          <Button
            onClick={() => {
              setInviteOpen(true);
              setInviteError(null);
            }}
            className="gap-2 shrink-0 self-start sm:self-auto"
          >
            <UserPlusIcon className="size-4" />
            {t("members.invite")}
          </Button>
        )}
      </div>

      {/* Non-admin notice */}
      {!canManageMembers && !loading && (
        <div className="flex items-center gap-2.5 rounded-lg border border-border/60 bg-muted/30 px-3.5 py-2.5 text-xs text-muted-foreground">
          <ShieldCheckIcon className="size-4 text-primary shrink-0" />
          <span>{t("members.restrictedDesc")}</span>
        </div>
      )}

      {/* Notifications */}
      {successMessage && (
        <div className="flex items-center gap-2 rounded-lg bg-emerald-500/10 border border-emerald-500/20 px-3.5 py-2.5 text-xs font-medium text-emerald-700 dark:text-emerald-400 animate-in fade-in">
          <CheckCircle2Icon className="size-4 shrink-0" />
          <span>{successMessage}</span>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-lg bg-destructive/10 border border-destructive/20 px-3.5 py-2.5 text-xs font-medium text-destructive">
          <AlertCircleIcon className="size-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Members table card */}
      <Card className="border-border/60">
        <CardContent className="p-0">
          {loading ? (
            <div className="flex items-center justify-center p-12 text-muted-foreground">
              <Loader2Icon className="size-5 animate-spin mr-2" />
              <span className="text-sm">Loading members...</span>
            </div>
          ) : members.length === 0 ? (
            <div className="p-8 text-center text-sm text-muted-foreground">
              {t("members.empty")}
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("members.email")}</TableHead>
                  <TableHead className="w-36">{t("members.role")}</TableHead>
                  <TableHead className="w-36">{t("members.joined")}</TableHead>
                  {canManageMembers && <TableHead className="w-24 text-right">{t("members.actions")}</TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {members.map((member) => {
                  const isLastAdmin = member.role === "admin" && adminCount <= 1;
                  const isUpdating = updatingId === member.id;

                  return (
                    <TableRow key={member.id}>
                      {/* Name & Email */}
                      <TableCell>
                        <div className="flex items-center gap-3">
                          <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary font-semibold text-xs uppercase">
                            {member.name ? member.name[0] : member.email[0]}
                          </div>
                          <div className="min-w-0">
                            {member.name && (
                              <p className="font-medium text-foreground text-sm leading-tight">
                                {member.name}
                              </p>
                            )}
                            <p className="font-mono text-xs text-muted-foreground truncate">
                              {member.email}
                            </p>
                          </div>
                        </div>
                      </TableCell>

                      {/* Role selection or badge */}
                      <TableCell>
                        {canManageMembers ? (
                          <div className="flex items-center gap-2">
                            <Select
                              value={member.role}
                              onValueChange={(val) =>
                                handleRoleChange(member, val as WorkspaceRole)
                              }
                              disabled={isUpdating || isLastAdmin}
                            >
                              <SelectTrigger className="h-8 text-xs w-32">
                                <SelectValue />
                              </SelectTrigger>
                              <SelectContent>
                                <SelectItem value="admin">
                                  {t("members.roleAdmin")}
                                </SelectItem>
                                <SelectItem value="builder">
                                  {t("members.roleBuilder")}
                                </SelectItem>
                                <SelectItem value="operator">
                                  {t("members.roleOperator")}
                                </SelectItem>
                                <SelectItem value="viewer">
                                  {t("members.roleViewer")}
                                </SelectItem>
                              </SelectContent>
                            </Select>
                            {isUpdating && (
                              <Loader2Icon className="size-3.5 animate-spin text-muted-foreground" />
                            )}
                          </div>
                        ) : (
                          <Badge
                            variant="outline"
                            className={cn(
                              "text-xs capitalize font-normal border",
                              ROLE_COLORS[member.role]
                            )}
                          >
                            {t(
                              ("members.role" +
                                member.role.charAt(0).toUpperCase() +
                                member.role.slice(1)) as
                                | "members.roleAdmin"
                                | "members.roleBuilder"
                                | "members.roleOperator"
                                | "members.roleViewer"
                            )}
                          </Badge>
                        )}
                      </TableCell>

                      {/* Joined Date */}
                      <TableCell className="text-xs text-muted-foreground font-mono">
                        {new Date(member.created_at).toLocaleDateString()}
                      </TableCell>

                      {/* Contextual Actions */}
                      {canManageMembers && (
                        <TableCell className="text-right">
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            className="text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                            title={isLastAdmin ? t("members.cannotRemoveLastAdmin") : t("members.remove")}
                            disabled={isLastAdmin}
                            onClick={() => {
                              setRemovingMember(member);
                              setRemoveError(null);
                            }}
                          >
                            <Trash2Icon className="size-4" />
                          </Button>
                        </TableCell>
                      )}
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {/* Invite Member Dialog */}
      <Dialog open={inviteOpen} onOpenChange={setInviteOpen}>
        <DialogContent size="md">
          <form onSubmit={handleInvite} className="space-y-4">
            <DialogHeader>
              <DialogTitle>{t("members.invite")}</DialogTitle>
              <DialogDescription>{t("members.inviteDesc")}</DialogDescription>
            </DialogHeader>

            <div className="space-y-3 py-2">
              <div className="space-y-1.5">
                <Label htmlFor="invite-email">{t("members.email")}</Label>
                <Input
                  id="invite-email"
                  type="email"
                  placeholder="collaborator@company.com"
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  disabled={inviting}
                  required
                  autoFocus
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="invite-role">{t("members.role")}</Label>
                <Select
                  value={inviteRole}
                  onValueChange={(val) => setInviteRole(val as WorkspaceRole)}
                  disabled={inviting}
                >
                  <SelectTrigger id="invite-role">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="builder">
                      <div className="text-left">
                        <span className="font-medium">{t("members.roleBuilder")}</span>
                        <p className="text-[0.7rem] text-muted-foreground">
                          {t("members.roleDescBuilder")}
                        </p>
                      </div>
                    </SelectItem>
                    <SelectItem value="operator">
                      <div className="text-left">
                        <span className="font-medium">{t("members.roleOperator")}</span>
                        <p className="text-[0.7rem] text-muted-foreground">
                          {t("members.roleDescOperator")}
                        </p>
                      </div>
                    </SelectItem>
                    <SelectItem value="viewer">
                      <div className="text-left">
                        <span className="font-medium">{t("members.roleViewer")}</span>
                        <p className="text-[0.7rem] text-muted-foreground">
                          {t("members.roleDescViewer")}
                        </p>
                      </div>
                    </SelectItem>
                    <SelectItem value="admin">
                      <div className="text-left">
                        <span className="font-medium">{t("members.roleAdmin")}</span>
                        <p className="text-[0.7rem] text-muted-foreground">
                          {t("members.roleDescAdmin")}
                        </p>
                      </div>
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>

              {inviteError && (
                <p className="text-xs text-destructive">{inviteError}</p>
              )}
            </div>

            <DialogFooter className="gap-2 sm:justify-end">
              <Button
                type="button"
                variant="ghost"
                disabled={inviting}
                onClick={() => setInviteOpen(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={inviting} className="gap-2">
                {inviting && <Loader2Icon className="size-3.5 animate-spin" />}
                {inviting ? t("members.inviting") : t("members.invite")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Remove Member Confirmation Dialog */}
      <Dialog
        open={Boolean(removingMember)}
        onOpenChange={(open) => !open && setRemovingMember(null)}
      >
        <DialogContent size="md">
          <DialogHeader>
            <DialogTitle>{t("members.remove")}</DialogTitle>
            <DialogDescription>
              {removingMember &&
                t("members.confirmRemove", {
                  name: removingMember.name || "Member",
                  email: removingMember.email,
                })}
            </DialogDescription>
          </DialogHeader>

          {removeError && (
            <p className="text-xs text-destructive">{removeError}</p>
          )}

          <DialogFooter className="gap-2 sm:justify-end mt-4">
            <Button
              type="button"
              variant="ghost"
              disabled={removing}
              onClick={() => setRemovingMember(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={removing}
              onClick={handleRemoveConfirm}
              className="gap-2"
            >
              {removing && <Loader2Icon className="size-3.5 animate-spin" />}
              {t("members.remove")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
