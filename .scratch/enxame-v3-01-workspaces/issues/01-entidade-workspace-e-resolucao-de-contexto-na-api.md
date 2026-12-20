# 01: Entidade Workspace e Resolução de Contexto de Tenant na API

**What to build:** Permitir a criação e listagem de Workspaces na plataforma e fazer com que todas as requisições à API identifiquem automaticamente qual Workspace está ativo através de headers de requisição (`X-Workspace-ID` ou token de autorização), com fallback automático para o workspace `default` em execuções locais sem autenticação explícita.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Criação da tabela `workspaces` no PostgreSQL com campos `id` (UUID), `slug` (único), `name`, `status` (`active`, `suspended`), `created_at` e `updated_at`.
- [x] Migration que insere o Workspace padrão `default` (slug: `default`, UUID estático fixo).
- [x] Endpoints de API em `/api/v1/workspaces`: `POST` (criar novo workspace com validação de slug único) e `GET` (listar workspaces ativos).
- [x] Dependência de injeção FastAPI (`WorkspaceDep`) que inspeciona o header da requisição, valida o workspace no banco e injeta o objeto de contexto no estado da requisição.
- [x] Quando o header não for fornecido, a dependência resolve transparentemente o workspace `default` sem gerar erro `401/403`, mantendo retrocompatibilidade local.
- [x] Testes unitários e de integração cobrindo a resolução de tenant válida, resolução com fallback `default` e rejeição de IDs de workspace inexistentes com status 404.
