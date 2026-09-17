import type { ChannelMode, ChannelStatus, ChannelType } from "@/lib/api";

export type { ChannelMode, ChannelStatus, ChannelType };

export const REQUIRED_CREDENTIALS_BY_TYPE: Record<ChannelType, string[]> = {
  whatsapp: ["phone_number_id", "access_token"],
  telegram: ["bot_token"],
  zendesk: ["subdomain", "email", "api_token"],
  intercom: ["access_token"],
};

export function validateChannelCredentials(
  type: ChannelType,
  credentials: Record<string, unknown>,
  isSandbox = false,
): { ok: boolean; missingFields: string[] } {
  if (isSandbox) {
    return { ok: true, missingFields: [] };
  }
  const required = REQUIRED_CREDENTIALS_BY_TYPE[type] || [];
  const missingFields = required.filter((field) => {
    const val = credentials[field];
    return val === undefined || val === null || String(val).trim() === "";
  });
  return {
    ok: missingFields.length === 0,
    missingFields,
  };
}

export function buildChannelWebhookUrl(channelId: string, origin?: string): string {
  const path = `/api/v1/channels/${encodeURIComponent(channelId)}/webhook`;
  if (!origin) return path;
  return `${origin.replace(/\/+$/, "")}${path}`;
}

export function channelTypeColor(type: ChannelType): string {
  switch (type) {
    case "whatsapp":
      return "bg-emerald-500/10 text-emerald-600 border-emerald-500/20 dark:text-emerald-400";
    case "telegram":
      return "bg-sky-500/10 text-sky-600 border-sky-500/20 dark:text-sky-400";
    case "zendesk":
      return "bg-amber-500/10 text-amber-600 border-amber-500/20 dark:text-amber-400";
    case "intercom":
      return "bg-indigo-500/10 text-indigo-600 border-indigo-500/20 dark:text-indigo-400";
    default:
      return "bg-muted text-muted-foreground";
  }
}

export function channelTypeLabel(type: ChannelType): string {
  switch (type) {
    case "whatsapp":
      return "WhatsApp";
    case "telegram":
      return "Telegram";
    case "zendesk":
      return "Zendesk";
    case "intercom":
      return "Intercom";
    default:
      return type;
  }
}
