# 04 — Pesquisa Técnica: Conectores Zendesk e Intercom

Type: research
Status: resolved

## Question

Quais são os endpoints, formatos de payload de webhooks (notificação de tickets ou conversas abertas/atualizadas), modelos de permissão OAuth2/API Key e mecanismos de postagem de respostas (públicas vs notas internas de rascunho) no Zendesk e no Intercom para atuação dos agentes operacionais?

## Answer

A pesquisa detalhada de viabilidade e requisitos técnicos de integração com o Zendesk Support e a Intercom foi concluída e documentada em:
`C:\Users\lucas\Documents\enxame\.scratch\enxame-plataforma-v3\research\04-pesquisa-conectores-zendesk-e-intercom.md`

### Resumo dos Resultados:

1. **Zendesk Support:**
   - **Webhooks & HMAC:** O Zendesk utiliza a Webhooks API associada a Triggers com payloads JSON customizáveis via placeholders Liquid. A assinatura de webhook é enviada via `X-Zendesk-Webhook-Signature` com timestamp em `X-Zendesk-Webhook-Signature-Timestamp`, calculada via `Base64(HMAC-SHA256(secret, timestamp + body))`.
   - **Autenticação:** Suporta API Token (Basic Auth `email/token:api_token`) para conexões diretas de workspace e OAuth 2.0 (Bearer Token) para integrações multi-tenant.
   - **Tickets & Comentários:** O histórico é obtido via `GET /api/v2/tickets/{id}/comments.json`. Respostas são postadas via `PUT /api/v2/tickets/{id}.json` com `comment.public: true` (resposta pública) ou `comment.public: false` (nota interna privada / modo copiloto).
   - **Rate limits e Loops:** Limites de 200 a 700 req/min por conta. Loops de automação são prevenidos via regras em Triggers (`Update via is not API`, checagem de autor e tag guard `enxame_bot_replied`).

2. **Intercom API:**
   - **Webhooks & HMAC:** Eventos baseados em tópicos (`conversation.user.created`, `conversation.user.replied`, etc.). Assinatura entregue via `X-Hub-Signature` (`sha1={hex_digest}` de HMAC-SHA1 com `client_secret` e raw body). Requer retorno HTTP 2xx em até **5 segundos** (exige ingestão assíncrona imediata para evitar cancelamento e suspensão temporária do webhook).
   - **Autenticação:** Workspace Access Token para integrações privadas e OAuth 2.0 para apps públicos com header `Intercom-Version: 2.16`.
   - **Conversations API:** Histórico lido em `GET /conversations/{id}`. Respostas enviadas via `POST /conversations/{id}/reply` alternando `message_type: "comment"` (pública) e `message_type: "note"` (nota interna). Handoff humano realizado via `POST /conversations/{id}/parts` (`message_type: "assignment"`).
   - **Rate limits e Loops:** Limite de 1.000 req/min por workspace. Loops são prevenidos filtrando estritamente tópicos de usuário e ignorando eventos gerados por admins/bots.

3. **Arquitetura Enxame v3.0:**
   - Unificação sob a abstração de `Channel` (credenciais criptografadas por workspace) e `Thread` (vinculada a `ticket_id` ou `conversation_id`).
   - Suporte nativo a dois modos de operação configuráveis por canal: **Piloto Seguro** (rascunho em nota interna amarela/privada para validação humana) e **Autônomo** (resposta pública direta com ferramenta de handoff/escalação).

