# 03 — Pesquisa Técnica: APIs de Mensageria (WhatsApp Cloud API e Telegram)

Type: research
Status: resolved

## Question

Quais são os requisitos de autenticação, formato de webhooks, handshake de verificação, limites de taxa (rate limits), ciclo de vida de tokens de acesso e suporte a envio de mídia/áudio da Meta WhatsApp Cloud API e da Telegram Bot API que impactam a arquitetura de canais de um hub multi-tenant?

## Answer

A pesquisa detalhada foi concluída com base nas fontes e especificações oficiais da Meta Graph API (v20.0/v21.0) e da Telegram Bot API. Os principais pontos identificados para a arquitetura multi-tenant do Enxame v3.0 são:

1. **Meta WhatsApp Cloud API**:
   - **Autenticação e Tokens**: Uso de **System User Tokens** permanentes ("Nunca expira") associados à conta WABA com escopo de gerenciamento de mensagens, eliminando refresh rotineiro.
   - **Webhook & Handshake**: Handshake síncrono via `GET` com `hub.verify_token` e devolução obrigatória do `hub.challenge` em texto puro com HTTP 200. Eventos chegam via `POST` assinados com `X-Hub-Signature-256` (HMAC-SHA256 calculado com o `APP_SECRET`).
   - **Deduplicação**: Chave global única `messages[].id` (`wamid.xxx`) controlada via idempotência no Redis (TTL de 24h).
   - **Janela de Atendimento (24h)**: Mensagens livres de sessão são permitidas apenas dentro da janela de 24h após a última interação do cliente. Fora da janela, o agente é obrigado a enviar **Message Templates** pré-aprovados pela Meta.
   - **Mídia e Áudio**: Download em 2 etapas (GET no `media_id` para obter URL temporária da CDN lookaside + GET na URL fornecida mantendo o cabeçalho `Authorization: Bearer <token>`). Para envio de áudio/voz nativo, requer formato `audio/ogg; codecs=opus`.

2. **Telegram Bot API**:
   - **Webhook & Segurança**: Configuração programática via `POST /setWebhook` com `secret_token`. Validação por cabeçalho `X-Telegram-Bot-Api-Secret-Token`.
   - **Identificadores e Deduplicação**: `update_id` sequencial por bot para deduplicação global, e chave composta `(chat_id, message_id)` para rastreamento de threads e mensagens.
   - **Rate Limits**: Limite estrito de 1 msg/segundo por chat e 30 msgs/segundo global por bot. Tratamento via fila com token-bucket e resposta a HTTP 429 respeitando o parâmetro `retry_after`.
   - **Mídia e Áudio**: Download via `getFile` seguido de fetch na URL de arquivo (`/file/bot<token>/<path>`). Envio de áudio com formato de onda na interface nativa usando `sendVoice` (`audio/ogg; codecs=opus`).

3. **Arquitetura Multi-Tenant do Enxame**:
   - **Isolamento de Credenciais**: Tabela `channels` vinculada a `workspace_id`, com colunas de identificadores públicos (`phone_number_id`, `bot_id`) e coluna `credentials_encrypted` (AES-256-GCM / Envelope Encryption) para tokens e segredos.
   - **Roteamento Dinâmico de Webhooks**:
     - *Telegram*: Rota dedicada por canal (`/api/v1/webhooks/telegram/{channel_id}`) com validação direta do `secret_token` em $O(1)$.
     - *WhatsApp Cloud*: Endpoint unificado (`/api/v1/webhooks/whatsapp`) para o App SaaS da Meta, roteando internamente via `metadata.phone_number_id` para localizar o `Channel` e o `workspace_id`, com suporte opcional a subcaminho para cenários BYO App.
   - **Pipeline Assíncrono**: Desacoplamento total entre o receptor do webhook (que valida assinatura, verifica idempotência e responde HTTP 200 em < 200ms) e os workers de IA/LangGraph em segundo plano.

O relatório técnico completo, estruturado com payloads de exemplo e fontes oficiais, está documentado em:
- [03-pesquisa-apis-de-mensageria-whatsapp-e-telegram.md](../research/03-pesquisa-apis-de-mensageria-whatsapp-e-telegram.md)
