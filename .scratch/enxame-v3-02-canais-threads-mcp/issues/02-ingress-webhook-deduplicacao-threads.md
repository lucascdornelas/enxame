# 02: Ingress de Webhook, Deduplicação Idempotente e Gestão de Threads

**What to build:** Implementar o recebimento assíncrono e unificado de mensagens externas via webhook, com validação de assinaturas de integridade criptográfica, handshake automático da Meta, deduplicação de mensagens e agrupamento histórico contínuo em Threads.

**Blocked by:** 01: Entidade Channel e CRUD de Canais por Workspace

**Status:** resolved

- [x] Criação das tabelas `threads` (sessão da conversa com contato externo) e `thread_messages` (mensagens inbound e outbound) vinculadas ao `workspace_id`.
- [x] Restrição de unicidade idempotente em `(channel_id, external_message_id)` para impedir o reprocessamento de turnos duplicados.
- [x] Migration Alembic criando as tabelas `threads` e `thread_messages` com índices compostos.
- [x] Endpoint unificado de webhook `/api/v1/channels/{channel_id}/webhook`:
  - `GET`: Tratamento do handshake de verificação da Meta WhatsApp (`hub.challenge` e `hub.verify_token`).
  - `POST`: Verificação de assinatura HMAC (WhatsApp e Zendesk) e secret header (Telegram).
  - Deduplicação rápida: mensagens repetidas retornam HTTP 200 sem disparar novo turno.
  - Gravação da mensagem `inbound` na `Thread` correspondente (criando a thread caso seja o primeiro contato).
  - Resposta imediata HTTP 200 para cumprir SLAs estritos (<5s das plataformas externas) e enfileiramento da tarefa de processamento.
- [x] Testes unitários com mocks de payloads reais do WhatsApp, Telegram e Zendesk cobrindo handshake, assinaturas válidas e rejeição de mensagens forjadas (401).

## Notas de implementação

- **Assinatura sobre o corpo bruto.** `read_capped_body` é chamado antes de qualquer parse; re-serializar o JSON verificaria um documento que o remetente nunca assinou. Comparação sempre com `hmac.compare_digest`.
- **`app_secret` novo em `WhatsAppCredentials`.** O `verify_token` só protege o handshake; o que assina o `X-Hub-Signature-256` é o app secret da Meta. Opcional para não quebrar canais já registrados — canal sem ele loga `channel_webhook.unverified` em warning.
- **Workspace vem do canal, nunca do header.** `X-Workspace-ID` é como a interface diz qual tenant está olhando; um remetente externo não escolhe onde sua mensagem cai. Coberto por teste unit e integração.
- **404 igual para canal inexistente e canal pausado.** Mesma frase, mesmo status — distinguir transformaria o endpoint em oráculo de quais `channel_id` existem (mesmo raciocínio de `hooks.HOOK_NOT_FOUND`).
- **200 é o padrão.** Status callbacks, corpo não-JSON, falha do broker: tudo registrado e reconhecido. A Meta desabilita subscription que falha demais; só assinatura inválida (401) e canal inalcançável (404) recusam.
- **Commit antes do publish**, mesma ordem de `services.trigger_firing` — um worker não pode receber o id de uma linha que ainda não é durável. Teste unitário `test_the_message_is_committed_before_it_is_published` fixa isso.
- **Chave de dedupe por canal:** `wamid` (WhatsApp), `update_id` (Telegram — único por bot, ao contrário de `message_id`), `{ticket_id}:{comment_id}` (Zendesk — chavear só no ticket faria toda resposta virar duplicata).
- **Task publicada por nome** (`PROCESS_CHANNEL_MESSAGE_TASK` em `tasks.celery_app`), não por import: carregar o runtime do agente no processo web colocaria o SLA de 5s atrás do import do LangGraph. O consumidor da task é o Ticket 03.

## Resultado

- Backend unit: **981 passed** (961 antes; +20).
- Integração: **149 passed** (141 antes; +8). As 4 falhas restantes em `test_api_agents.py`/`test_api_knowledge.py` são pré-existentes — confirmadas com `git stash` em árvore limpa.
- `ruff check` e `ruff format` limpos. Migration `0012` aplicada no Docker (`alembic_version = 0012`).

## Arquivos

- `apps/api/src/enxame/services/channel_webhook.py` — verificadores de assinatura e extratores de payload (funções puras).
- `apps/api/src/enxame/api/routes/channel_webhooks.py` — rotas GET/POST.
- `apps/api/alembic/versions/0012_threads.py` — migration.
- `apps/api/tests/unit/test_api_channel_webhooks.py`, `apps/api/tests/integration/test_api_channel_webhooks.py`.
