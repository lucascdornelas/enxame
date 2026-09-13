# 02: Ingress de Webhook, Deduplicação Idempotente e Gestão de Threads

**What to build:** Implementar o recebimento assíncrono e unificado de mensagens externas via webhook, com validação de assinaturas de integridade criptográfica, handshake automático da Meta, deduplicação de mensagens e agrupamento histórico contínuo em Threads.

**Blocked by:** 01: Entidade Channel e CRUD de Canais por Workspace

**Status:** ready-for-agent

- [ ] Criação das tabelas `threads` (sessão da conversa com contato externo) e `thread_messages` (mensagens inbound e outbound) vinculadas ao `workspace_id`.
- [ ] Restrição de unicidade idempotente em `(channel_id, external_message_id)` para impedir o reprocessamento de turnos duplicados.
- [ ] Migration Alembic criando as tabelas `threads` e `thread_messages` com índices compostos.
- [ ] Endpoint unificado de webhook `/api/v1/channels/{channel_id}/webhook`:
  - `GET`: Tratamento do handshake de verificação da Meta WhatsApp (`hub.challenge` e `hub.verify_token`).
  - `POST`: Verificação de assinatura HMAC (WhatsApp e Zendesk) e secret header (Telegram).
  - Deduplicação rápida: mensagens repetidas retornam HTTP 200 sem disparar novo turno.
  - Gravação da mensagem `inbound` na `Thread` correspondente (criando a thread caso seja o primeiro contato).
  - Resposta imediata HTTP 200 para cumprir SLAs estritos (<5s das plataformas externas) e enfileiramento da tarefa de processamento.
- [ ] Testes unitários com mocks de payloads reais do WhatsApp, Telegram e Zendesk cobrindo handshake, assinaturas válidas e rejeição de mensagens forjadas (401).
