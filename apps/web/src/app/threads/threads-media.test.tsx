import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { MessageMedia } from "@/components/media/message-media";
import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";
import type { ThreadMessage } from "@/lib/api";

function renderWithI18n(node: React.ReactNode) {
  return renderToStaticMarkup(
    <I18nProvider value={{ locale: "en-US", dictionary: enUS }}>
      {node}
    </I18nProvider>,
  );
}

describe("Threads message bubbles with media attachments", () => {
  const audioMessage: ThreadMessage = {
    id: "msg-1",
    thread_id: "th-1",
    workspace_id: "ws-1",
    channel_id: "ch-wa",
    direction: "inbound",
    external_message_id: "ext-1",
    role: "user",
    content: "Please check this voice memo",
    media_urls: ["https://media.enxame.test/audios/voice-customer.ogg"],
    run_id: null,
    created_at: "2026-09-16T10:00:00Z",
  };

  const multiMediaMessage: ThreadMessage = {
    id: "msg-2",
    thread_id: "th-1",
    workspace_id: "ws-1",
    channel_id: "ch-wa",
    direction: "outbound",
    external_message_id: "ext-2",
    role: "assistant",
    content: "Here is your requested receipt and receipt audio confirmation",
    media_urls: [
      "https://media.enxame.test/audios/agent-response.mp3",
      "https://media.enxame.test/images/receipt-october.png",
      "https://media.enxame.test/docs/invoice-3829.pdf",
    ],
    run_id: "run-abc12345",
    created_at: "2026-09-16T10:01:00Z",
  };

  const pilotMediaMessage: ThreadMessage = {
    id: "msg-3",
    thread_id: "th-1",
    workspace_id: "ws-1",
    channel_id: "ch-wa",
    direction: "outbound",
    external_message_id: "ext-3",
    role: "assistant",
    content: "Draft response pending supervisor approval",
    media_urls: ["https://media.enxame.test/spreadsheets/audit_report.xlsx"],
    run_id: "run-pilot999",
    created_at: "2026-09-16T10:02:00Z",
  };

  it("renders inbound message bubble with audio player and voice note filename", () => {
    const html = renderWithI18n(
      <div className="flex flex-col items-start">
        <div className="bg-muted text-foreground rounded-2xl p-3.5 space-y-2">
          {audioMessage.content && <p>{audioMessage.content}</p>}
          <MessageMedia mediaUrls={audioMessage.media_urls} variant="inbound" />
        </div>
      </div>,
    );

    expect(html).toContain("Please check this voice memo");
    expect(html).toContain('data-slot="audio-player"');
    expect(html).toContain("voice-customer.ogg");
    expect(html).toContain("<audio");
    expect(html).toContain('src="https://media.enxame.test/audios/voice-customer.ogg"');
  });

  it("renders outbound message bubble with multiple mixed media (audio, image, document)", () => {
    const html = renderWithI18n(
      <div className="flex flex-col items-end">
        <div className="bg-primary text-primary-foreground rounded-2xl p-3.5 space-y-2">
          {multiMediaMessage.content && <p>{multiMediaMessage.content}</p>}
          <MessageMedia mediaUrls={multiMediaMessage.media_urls} variant="outbound" />
        </div>
      </div>,
    );

    expect(html).toContain("Here is your requested receipt");
    // Audio player check
    expect(html).toContain('data-slot="audio-player"');
    expect(html).toContain("agent-response.mp3");

    // Image lightbox preview check
    expect(html).toContain('data-slot="image-thumbnail-container"');
    expect(html).toContain('src="https://media.enxame.test/images/receipt-october.png"');

    // Document attachment check
    expect(html).toContain('data-slot="document-attachment"');
    expect(html).toContain("invoice-3829.pdf");
    expect(html).toContain("pdf");
  });

  it("renders pilot mode message with appropriate amber styling for media attachment", () => {
    const html = renderWithI18n(
      <div className="flex flex-col items-end">
        <div className="bg-amber-500/10 border border-amber-500/30 rounded-2xl p-3.5 space-y-2">
          {pilotMediaMessage.content && <p>{pilotMediaMessage.content}</p>}
          <MessageMedia mediaUrls={pilotMediaMessage.media_urls} variant="pilot" />
        </div>
      </div>,
    );

    expect(html).toContain("Draft response pending supervisor approval");
    expect(html).toContain('data-slot="document-attachment"');
    expect(html).toContain("audit_report.xlsx");
    expect(html).toContain("xlsx");
    expect(html).toContain("bg-amber-500/10");
  });

  it("renders audio formats: ogg opus, mp3, and wav", () => {
    const audioFormats = [
      "https://example.com/audio/voice.ogg",
      "https://example.com/audio/voice.opus",
      "https://example.com/audio/clip.mp3",
      "https://example.com/audio/call.wav",
    ];

    const html = renderWithI18n(<MessageMedia mediaUrls={audioFormats} />);

    // Count audio players
    const audioPlayerMatches = html.match(/data-slot="audio-player"/g);
    expect(audioPlayerMatches).toHaveLength(4);
    expect(html).toContain("voice.ogg");
    expect(html).toContain("voice.opus");
    expect(html).toContain("clip.mp3");
    expect(html).toContain("call.wav");
  });
});
