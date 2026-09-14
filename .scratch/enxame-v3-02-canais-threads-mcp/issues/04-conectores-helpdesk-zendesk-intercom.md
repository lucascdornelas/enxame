# 04: Conectores de Helpdesk: Zendesk e Intercom (Modo Piloto e Autônomo)

**What to build:** Permitir a atuação de agentes em sistemas de Helpdesk (Zendesk Support e Intercom), suportando tanto respostas públicas para o cliente final quanto rascunhos em notas internas privadas para validação do operador humano (modo piloto seguro).

**Blocked by:** 02: Ingress de Webhook, Deduplicação Idempotente e Gestão de Threads

**Status:** resolved

- [x] Adaptador de egress para Zendesk Support API (`POST /api/v2/tickets/{id}/comments.json`):
  - Suporte ao modo `draft_internal_note` (`public: false`) para postagem de rascunhos de resposta auditáveis.
  - Suporte ao modo `autonomous` (`public: true`) para atendimento direto.
  - Marcação de tags no ticket para impedir loops de auto-resposta em webhooks disparados pelo próprio agente.
- [x] Adaptador de egress para Intercom API v2.16 (`POST /conversations/{id}/reply`):
  - Alternância entre `message_type: "note"` (nota interna) e `message_type: "comment"` (resposta pública).
- [x] Integração dos adaptadores à task `process_channel_message`.
- [x] Testes de integração simulando tickets abertos no Zendesk e Intercom, verificando a criação de notas internas no modo piloto e respostas públicas no modo autônomo.

## Notas de implementação

- **Zendesk Support Egress:**
  - `send_zendesk_comment` implementa autenticação HTTP Basic (`{email}/token`, `api_token`).
  - Alterna entre `public: true` (modo autônomo) e `public: false` (modo piloto/draft_internal_note).
  - Inclui a tag `enxame_agent` no payload de comentário/ticket para evitar loops de auto-resposta em webhooks.
- **Intercom API v2.16 Egress:**
  - `send_intercom_reply` envia respostas com cabeçalho `Intercom-Version: 2.16` e token Bearer.
  - Alterna dinamicamente entre `message_type: "note"` (nota interna) e `message_type: "comment"` (resposta pública).
- **Integração no Despacho do Pipeline:**
  - `dispatch_channel_message` roteia para os adaptadores de Zendesk e Intercom respeitando o `channel.mode` configurado no banco.
  - `process_channel_message` executa o agente e despacha o texto resultante através do conector correspondente.
- **Testes Unitários e de Pipeline:**
  - `test_channel_egress.py`: 12 testes cobrindo WhatsApp, Telegram, Zendesk e Intercom em modos autônomo e rascunho/nota interna.
  - `test_channel_pipeline.py`: 10 testes cobrindo fluxos completos de múltiplos turnos com WhatsApp, Telegram, Zendesk e Intercom em ambos os modos operacionais.

## Resultado

- Backend unit: **1005 passed** (995 antes; +10).
- `ruff check` e `ruff format` limpos.

