# 01: Entidade Channel e CRUD de Canais por Workspace

**What to build:** Permitir o cadastro, listagem, consulta e remoção de Canais de comunicação (WhatsApp Cloud API, Telegram, Zendesk e Intercom) no Workspace ativo, mantendo credenciais isoladas e mascaradas.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Criação da tabela `channels` no PostgreSQL com campos `id` (UUID), `workspace_id` (FK para `workspaces.id`), `name`, `type` (`whatsapp`, `telegram`, `zendesk`, `intercom`), `mode` (`autonomous`, `draft_internal_note`), `agent_id` (FK opcional para `agents.id`), `credentials` (JSONB com tokens e secrets), `status` (`active`, `paused`), `created_at` e `updated_at`.
- [ ] Migration Alembic criando a tabela `channels` e índices em `(workspace_id, type)` e `(workspace_id, id)`.
- [ ] Endpoints de API em `/api/v1/channels`:
  - `POST` (criar canal no Workspace ativo com validação de credenciais por tipo de canal).
  - `GET` (listar canais pertencentes estritamente ao Workspace ativo com segredos mascarados).
  - `GET /{channel_id}` (recuperar detalhes do canal).
  - `DELETE /{channel_id}` (remover canal).
- [ ] Validação garantindo que o `agent_id` associado ao canal pertença obrigatoriamente ao mesmo Workspace.
- [ ] Testes unitários e de integração cobrindo criação, listagem, validação de schema de credenciais e isolamento estrito contra acessos de outros workspaces (404).
