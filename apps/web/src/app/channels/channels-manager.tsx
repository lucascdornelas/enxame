"use client";

import {
  CheckIcon,
  CopyIcon,
  GlobeIcon,
  Loader2Icon,
  PlusIcon,
  RadioIcon,
  SmartphoneIcon,
  Trash2Icon,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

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
import { useI18n } from "@/i18n/context";
import { api, type Agent, type Channel, type ChannelMode, type ChannelType } from "@/lib/api";
import {
  buildChannelWebhookUrl,
  channelTypeColor,
  channelTypeLabel,
  validateChannelCredentials,
} from "@/lib/channels";
import { useCurrentMember } from "@/lib/use-current-member";

interface ChannelsManagerProps {
  initialChannels: Channel[];
  agents: Agent[];
}

export function ChannelsManager({ initialChannels, agents }: ChannelsManagerProps) {
  const { t } = useI18n();
  const { canDelete, canViewSecrets } = useCurrentMember();

  const [channels, setChannels] = useState<Channel[]>(initialChannels);
  const [createOpen, setCreateOpen] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Form states
  const [name, setName] = useState("");
  const [type, setType] = useState<ChannelType>("whatsapp");
  const [mode, setMode] = useState<ChannelMode>("autonomous");
  const [agentId, setAgentId] = useState<string>("none");
  const [isSandbox, setIsSandbox] = useState(false);
  const [credentials, setCredentials] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState(false);
  const [updatingSandboxId, setUpdatingSandboxId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Delete modal state
  const [deletingChannel, setDeletingChannel] = useState<Channel | null>(null);
  const [deleting, setDeleting] = useState(false);

  function resetForm() {
    setName("");
    setType("whatsapp");
    setMode("autonomous");
    setAgentId("none");
    setIsSandbox(false);
    setCredentials({});
    setError(null);
  }

  function handleCredentialChange(field: string, val: string) {
    setCredentials((prev) => ({ ...prev, [field]: val }));
  }

  async function handleCopyWebhook(channelId: string) {
    const origin = typeof window !== "undefined" ? window.location.origin : "";
    const url = buildChannelWebhookUrl(channelId, origin);
    try {
      await navigator.clipboard.writeText(url);
      setCopiedId(channelId);
      setTimeout(() => setCopiedId(null), 2000);
    } catch {
      // Fallback if clipboard API is restricted
    }
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) {
      setError(t("error.field.required", { field: t("channels.name") }));
      return;
    }

    const validation = validateChannelCredentials(type, credentials, isSandbox);
    if (!validation.ok) {
      setError(`Missing required credentials for ${channelTypeLabel(type)}: ${validation.missingFields.join(", ")}`);
      return;
    }

    setSubmitting(true);
    setError(null);

    try {
      const created = await api.createChannel({
        name: name.trim(),
        type,
        mode,
        agent_id: agentId !== "none" ? agentId : null,
        credentials,
        is_sandbox: isSandbox,
      });
      setChannels((prev) => [created, ...prev]);
      setCreateOpen(false);
      resetForm();
    } catch (err: unknown) {
      const msg =
        typeof err === "object" && err !== null && "detail" in err
          ? String((err as { detail: unknown }).detail)
          : err instanceof Error
            ? err.message
            : "Failed to create channel";
      setError(msg);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleToggleSandbox(channel: Channel) {
    setUpdatingSandboxId(channel.id);
    try {
      const nextVal = !channel.is_sandbox;
      const updated = await api.updateChannel(channel.id, { is_sandbox: nextVal });
      setChannels((prev) =>
        prev.map((c) =>
          c.id === channel.id
            ? { ...c, is_sandbox: updated.is_sandbox ?? nextVal }
            : c,
        ),
      );
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to update channel sandbox mode";
      setError(msg);
    } finally {
      setUpdatingSandboxId(null);
    }
  }

  async function handleDeleteConfirm() {
    if (!deletingChannel) return;
    setDeleting(true);
    try {
      await api.deleteChannel(deletingChannel.id);
      setChannels((prev) => prev.filter((c) => c.id !== deletingChannel.id));
      setDeletingChannel(null);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to delete channel";
      setError(msg);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">{t("channels.title")}</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">{t("channels.intro")}</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" asChild className="gap-2">
            <Link href="/channels/simulator">
              <SmartphoneIcon className="size-4" />
              {t("channels.simulatorShortcut")}
            </Link>
          </Button>
          <Button onClick={() => setCreateOpen(true)} className="gap-2">
            <PlusIcon className="size-4" />
            {t("channels.new")}
          </Button>
        </div>
      </div>

      {channels.length === 0 ? (
        <Card className="border-dashed">
          <CardContent className="flex flex-col items-center justify-center py-12 text-center">
            <div className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground mb-4">
              <RadioIcon className="size-6" />
            </div>
            <h3 className="text-base font-semibold">{t("channels.empty")}</h3>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">
              {t("channels.intro")}
            </p>
            <Button onClick={() => setCreateOpen(true)} variant="outline" className="mt-4 gap-2">
              <PlusIcon className="size-4" />
              {t("channels.new")}
            </Button>
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {channels.map((channel) => {
            const assignedAgent = agents.find((a) => a.id === channel.agent_id);
            const isCopied = copiedId === channel.id;

            return (
              <Card key={channel.id} className="relative overflow-hidden transition-all hover:shadow-sm">
                <CardContent className="p-5 space-y-4">
                  <div className="flex items-start justify-between gap-2">
                    <div className="space-y-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="outline" className={channelTypeColor(channel.type)}>
                          {channelTypeLabel(channel.type)}
                        </Badge>
                        <Badge
                          variant={channel.mode === "draft_internal_note" ? "secondary" : "default"}
                          className="text-[0.65rem] py-0"
                        >
                          {channel.mode === "draft_internal_note"
                            ? t("channels.modePilot")
                            : t("channels.modeAutonomous")}
                        </Badge>
                        {channel.is_sandbox && (
                          <Badge
                            variant="outline"
                            className="bg-amber-500/10 text-amber-600 border-amber-500/20 dark:text-amber-400 text-[0.65rem] py-0 font-medium"
                          >
                            {t("channels.sandboxBadge")}
                          </Badge>
                        )}
                      </div>
                      <h3 className="font-semibold text-base text-foreground truncate mt-1">
                        {channel.name}
                      </h3>
                    </div>

                    {canDelete && (
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        className="text-muted-foreground hover:text-destructive shrink-0"
                        onClick={() => setDeletingChannel(channel)}
                        aria-label={t("channels.delete")}
                      >
                        <Trash2Icon className="size-4" />
                      </Button>
                    )}
                  </div>

                  <div className="space-y-2 text-xs">
                    <div className="flex items-center justify-between text-muted-foreground">
                      <span>{t("channels.agent")}:</span>
                      <span className="font-medium text-foreground truncate max-w-[140px]">
                        {assignedAgent ? assignedAgent.name : t("channels.agentNone")}
                      </span>
                    </div>

                    <div className="rounded-md border border-border/60 bg-muted/40 p-2.5 space-y-1.5">
                      <div className="flex items-center justify-between text-[0.68rem] text-muted-foreground">
                        <span className="flex items-center gap-1 font-mono">
                          <GlobeIcon className="size-3" />
                          {t("channels.webhookUrl")}
                        </span>
                        <button
                          type="button"
                          onClick={() => handleCopyWebhook(channel.id)}
                          className="flex items-center gap-1 font-medium text-primary hover:underline"
                        >
                          {isCopied ? (
                            <>
                              <CheckIcon className="size-3 text-emerald-500" />
                              <span className="text-emerald-500">{t("channels.copied")}</span>
                            </>
                          ) : (
                            <>
                              <CopyIcon className="size-3" />
                              <span>{t("channels.copyWebhook")}</span>
                            </>
                          )}
                        </button>
                      </div>
                      <p className="font-mono text-[0.65rem] text-muted-foreground truncate select-all">
                        {buildChannelWebhookUrl(channel.id)}
                      </p>
                    </div>

                    <div className="flex items-center justify-between pt-1 border-t border-border/40 text-xs">
                      <div className="flex items-center gap-1.5">
                        <span className="text-muted-foreground">{t("channels.sandbox")}:</span>
                        {channel.is_sandbox ? (
                          <span className="font-semibold text-amber-600 dark:text-amber-400 text-[0.7rem]">
                            {t("channels.sandboxBadge")}
                          </span>
                        ) : (
                          <span className="text-muted-foreground text-[0.7rem]">Off</span>
                        )}
                      </div>
                      <button
                        type="button"
                        disabled={updatingSandboxId === channel.id}
                        onClick={() => handleToggleSandbox(channel)}
                        className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
                          channel.is_sandbox ? "bg-amber-500" : "bg-input"
                        } ${updatingSandboxId === channel.id ? "opacity-50 cursor-not-allowed" : ""}`}
                        title={t("channels.toggleSandbox")}
                        aria-label={t("channels.toggleSandbox")}
                      >
                        <span
                          aria-hidden="true"
                          className={`pointer-events-none inline-block size-4 transform rounded-full bg-background shadow-lg ring-0 transition duration-200 ease-in-out ${
                            channel.is_sandbox ? "translate-x-4" : "translate-x-0"
                          }`}
                        />
                      </button>
                    </div>

                    <Button
                      variant="outline"
                      size="sm"
                      asChild
                      className="w-full text-xs h-7 gap-1.5 mt-1"
                    >
                      <Link href={`/channels/simulator?channelId=${channel.id}`}>
                        <SmartphoneIcon className="size-3" />
                        <span>{t("simulator.title")}</span>
                      </Link>
                    </Button>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      {/* Dialog for New Channel */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent size="xl" className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <RadioIcon className="size-5 text-primary" />
              {t("channels.new")}
            </DialogTitle>
            <DialogDescription>{t("channels.intro")}</DialogDescription>
          </DialogHeader>

          <form onSubmit={handleCreate} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="ch-name">{t("channels.name")}</Label>
              <Input
                id="ch-name"
                placeholder="ex: WhatsApp Suporte N1"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={submitting}
                autoFocus
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label>{t("channels.type")}</Label>
                <Select
                  value={type}
                  onValueChange={(val) => {
                    setType(val as ChannelType);
                    setCredentials({});
                  }}
                  disabled={submitting}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="whatsapp">WhatsApp Cloud API</SelectItem>
                    <SelectItem value="telegram">Telegram Bot</SelectItem>
                    <SelectItem value="zendesk">Zendesk Support</SelectItem>
                    <SelectItem value="intercom">Intercom</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-2">
                <Label>{t("channels.mode")}</Label>
                <Select
                  value={mode}
                  onValueChange={(val) => setMode(val as ChannelMode)}
                  disabled={submitting}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="autonomous">{t("channels.modeAutonomous")}</SelectItem>
                    <SelectItem value="draft_internal_note">{t("channels.modePilot")}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="space-y-2">
              <Label>{t("channels.agent")}</Label>
              <Select value={agentId} onValueChange={setAgentId} disabled={submitting}>
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">{t("channels.agentNone")}</SelectItem>
                  {agents.map((agent) => (
                    <SelectItem key={agent.id} value={agent.id}>
                      {agent.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {/* Sandbox mode toggle */}
            <div className="flex items-start justify-between rounded-lg border border-border/70 p-3.5 bg-muted/20">
              <div className="space-y-1 pr-4">
                <Label htmlFor="ch-sandbox" className="text-sm font-medium cursor-pointer">
                  {t("channels.sandbox")}
                </Label>
                <p className="text-xs text-muted-foreground leading-relaxed">
                  {t("channels.sandboxDesc")}
                </p>
              </div>
              <input
                type="checkbox"
                id="ch-sandbox"
                checked={isSandbox}
                onChange={(e) => setIsSandbox(e.target.checked)}
                disabled={submitting}
                className="size-4 mt-0.5 rounded border-border accent-primary cursor-pointer shrink-0"
              />
            </div>

            {/* Dynamic credentials fields by type */}
            {!canViewSecrets ? (
              <div className="rounded-lg border border-border/70 bg-muted/30 p-4 text-xs text-muted-foreground">
                {t("members.restrictedDesc")}
              </div>
            ) : (
            <div className="rounded-lg border border-border/70 bg-muted/30 p-4 space-y-3">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                Credenciais: {channelTypeLabel(type)}
              </h4>

              {isSandbox && (
                <div className="rounded border border-amber-500/20 bg-amber-500/10 p-2.5 text-xs text-amber-600 dark:text-amber-400 font-medium">
                  {t("channels.sandboxCredentialsNotice")}
                </div>
              )}

              {type === "whatsapp" && (
                <>
                  <div className="space-y-1.5">
                    <Label htmlFor="wa-phone-id" className="text-xs">
                      Phone Number ID <span className="text-destructive">*</span>
                    </Label>
                    <Input
                      id="wa-phone-id"
                      placeholder="ex: 109876543210"
                      value={credentials.phone_number_id || ""}
                      onChange={(e) => handleCredentialChange("phone_number_id", e.target.value)}
                      disabled={submitting}
                      className="font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="wa-token" className="text-xs">
                      System User Access Token <span className="text-destructive">*</span>
                    </Label>
                    <Input
                      id="wa-token"
                      type="password"
                      placeholder="EAAB..."
                      value={credentials.access_token || ""}
                      onChange={(e) => handleCredentialChange("access_token", e.target.value)}
                      disabled={submitting}
                      className="font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="wa-verify" className="text-xs">
                      Webhook Verify Token (opcional)
                    </Label>
                    <Input
                      id="wa-verify"
                      placeholder="ex: enxame_token_secreto"
                      value={credentials.verify_token || ""}
                      onChange={(e) => handleCredentialChange("verify_token", e.target.value)}
                      disabled={submitting}
                      className="font-mono text-xs"
                    />
                  </div>
                </>
              )}

              {type === "telegram" && (
                <>
                  <div className="space-y-1.5">
                    <Label htmlFor="tg-token" className="text-xs">
                      Bot Token (@BotFather) <span className="text-destructive">*</span>
                    </Label>
                    <Input
                      id="tg-token"
                      type="password"
                      placeholder="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
                      value={credentials.bot_token || ""}
                      onChange={(e) => handleCredentialChange("bot_token", e.target.value)}
                      disabled={submitting}
                      className="font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="tg-secret" className="text-xs">
                      Webhook Secret Token (opcional)
                    </Label>
                    <Input
                      id="tg-secret"
                      placeholder="secret_token_telegram"
                      value={credentials.secret_token || ""}
                      onChange={(e) => handleCredentialChange("secret_token", e.target.value)}
                      disabled={submitting}
                      className="font-mono text-xs"
                    />
                  </div>
                </>
              )}

              {type === "zendesk" && (
                <>
                  <div className="space-y-1.5">
                    <Label htmlFor="zd-subdomain" className="text-xs">
                      Subdomínio Zendesk <span className="text-destructive">*</span>
                    </Label>
                    <div className="flex items-center gap-1.5">
                      <Input
                        id="zd-subdomain"
                        placeholder="minhaempresa"
                        value={credentials.subdomain || ""}
                        onChange={(e) => handleCredentialChange("subdomain", e.target.value)}
                        disabled={submitting}
                        className="font-mono text-xs"
                      />
                      <span className="text-xs text-muted-foreground whitespace-nowrap">.zendesk.com</span>
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="zd-email" className="text-xs">
                      E-mail do Operador / Agente <span className="text-destructive">*</span>
                    </Label>
                    <Input
                      id="zd-email"
                      type="email"
                      placeholder="admin@minhaempresa.com"
                      value={credentials.email || ""}
                      onChange={(e) => handleCredentialChange("email", e.target.value)}
                      disabled={submitting}
                      className="text-xs"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="zd-token" className="text-xs">
                      API Token <span className="text-destructive">*</span>
                    </Label>
                    <Input
                      id="zd-token"
                      type="password"
                      placeholder="token gerado no Admin Center"
                      value={credentials.api_token || ""}
                      onChange={(e) => handleCredentialChange("api_token", e.target.value)}
                      disabled={submitting}
                      className="font-mono text-xs"
                    />
                  </div>
                </>
              )}

              {type === "intercom" && (
                <>
                  <div className="space-y-1.5">
                    <Label htmlFor="ic-token" className="text-xs">
                      Access Token <span className="text-destructive">*</span>
                    </Label>
                    <Input
                      id="ic-token"
                      type="password"
                      placeholder="dG9rZW46..."
                      value={credentials.access_token || ""}
                      onChange={(e) => handleCredentialChange("access_token", e.target.value)}
                      disabled={submitting}
                      className="font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="ic-secret" className="text-xs">
                      Client Secret (opcional para HMAC)
                    </Label>
                    <Input
                      id="ic-secret"
                      type="password"
                      placeholder="secret_intercom"
                      value={credentials.client_secret || ""}
                      onChange={(e) => handleCredentialChange("client_secret", e.target.value)}
                      disabled={submitting}
                      className="font-mono text-xs"
                    />
                  </div>
                </>
              )}
            </div>
            )}

            {error && <p className="text-xs text-destructive font-medium">{error}</p>}

            <DialogFooter className="gap-2 sm:justify-end">
              <Button
                type="button"
                variant="ghost"
                disabled={submitting}
                onClick={() => {
                  setCreateOpen(false);
                  resetForm();
                }}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={submitting} className="gap-2">
                {submitting && <Loader2Icon className="size-3.5 animate-spin" />}
                {submitting ? "Salvando..." : t("channels.new")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation Dialog */}
      <Dialog open={deletingChannel !== null} onOpenChange={(open) => !open && setDeletingChannel(null)}>
        <DialogContent size="sm">
          <DialogHeader>
            <DialogTitle>{t("channels.delete")}</DialogTitle>
            <DialogDescription>{t("channels.deleteConfirm")}</DialogDescription>
          </DialogHeader>
          <div className="rounded bg-muted p-2.5 text-xs font-medium">
            {deletingChannel?.name} ({deletingChannel ? channelTypeLabel(deletingChannel.type) : ""})
          </div>
          <DialogFooter className="gap-2 sm:justify-end">
            <Button
              type="button"
              variant="ghost"
              disabled={deleting}
              onClick={() => setDeletingChannel(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={deleting}
              onClick={handleDeleteConfirm}
              className="gap-2"
            >
              {deleting && <Loader2Icon className="size-3.5 animate-spin" />}
              {t("channels.delete")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
