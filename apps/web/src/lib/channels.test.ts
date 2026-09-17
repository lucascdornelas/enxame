import { describe, expect, it } from "vitest";

import {
  buildChannelWebhookUrl,
  channelTypeColor,
  validateChannelCredentials,
  type ChannelType,
} from "./channels";

describe("channels helpers", () => {
  describe("buildChannelWebhookUrl", () => {
    it("builds relative webhook path when no origin is provided", () => {
      expect(buildChannelWebhookUrl("ch-123")).toBe("/api/v1/channels/ch-123/webhook");
    });

    it("builds absolute webhook url when origin is provided", () => {
      expect(buildChannelWebhookUrl("ch-123", "https://api.enxame.ai")).toBe(
        "https://api.enxame.ai/api/v1/channels/ch-123/webhook",
      );
    });
  });

  describe("validateChannelCredentials", () => {
    it("validates required fields for WhatsApp", () => {
      const invalid = validateChannelCredentials("whatsapp", {
        phone_number_id: "12345",
      });
      expect(invalid.ok).toBe(false);
      expect(invalid.missingFields).toContain("access_token");

      const valid = validateChannelCredentials("whatsapp", {
        phone_number_id: "12345",
        access_token: "meta-token",
        verify_token: "wh-verify",
      });
      expect(valid.ok).toBe(true);
      expect(valid.missingFields).toHaveLength(0);
    });

    it("validates required fields for Telegram", () => {
      const invalid = validateChannelCredentials("telegram", {});
      expect(invalid.ok).toBe(false);
      expect(invalid.missingFields).toContain("bot_token");

      const valid = validateChannelCredentials("telegram", {
        bot_token: "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
      });
      expect(valid.ok).toBe(true);
    });

    it("validates required fields for Zendesk", () => {
      const invalid = validateChannelCredentials("zendesk", {
        subdomain: "acme",
      });
      expect(invalid.ok).toBe(false);
      expect(invalid.missingFields).toContain("email");
      expect(invalid.missingFields).toContain("api_token");

      const valid = validateChannelCredentials("zendesk", {
        subdomain: "acme",
        email: "support@acme.com",
        api_token: "zd-token",
      });
      expect(valid.ok).toBe(true);
    });

    it("validates required fields for Intercom", () => {
      const invalid = validateChannelCredentials("intercom", {});
      expect(invalid.ok).toBe(false);
      expect(invalid.missingFields).toContain("access_token");

      const valid = validateChannelCredentials("intercom", {
        access_token: "intercom-token",
      });
      expect(valid.ok).toBe(true);
    });

    it("skips credential validation when channel is in sandbox mode", () => {
      const result = validateChannelCredentials("whatsapp", {}, true);
      expect(result.ok).toBe(true);
      expect(result.missingFields).toHaveLength(0);
    });
  });

  describe("channelTypeColor", () => {
    it("returns expected badge colors for channel types", () => {
      const types: ChannelType[] = ["whatsapp", "telegram", "zendesk", "intercom"];
      for (const t of types) {
        expect(typeof channelTypeColor(t)).toBe("string");
      }
    });
  });
});
