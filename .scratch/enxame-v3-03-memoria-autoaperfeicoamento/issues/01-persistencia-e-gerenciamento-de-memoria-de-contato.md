# 01: Persistência e Gerenciamento de Memória de Contato (CRUD e Expurgo LGPD)

**What to build:** Permitir o armazenamento estruturado de fatos e preferências sobre contatos externos por workspace (`contact_memories`), viabilizando que operadores consultem, criem, editem e excluam memórias através da API e da interface web, além de fornecer um mecanismo de expurgo total de dados do contato para conformidade com a LGPD.

**Blocked by:** None (can start immediately)

**Status:** closed

- [x] Tabela `contact_memories` com `id` (UUID), `workspace_id` (FK cascade), `external_contact_id` (String indexada), `channel_id` (UUID nullable FK set null/cascade), `fact` (Text), `category` (`preference`, `context`, `constraint`), `source_run_id` (UUID nullable FK set null), `created_at` e `updated_at`.
- [x] Índice composto em `(workspace_id, external_contact_id)` para busca rápida e isolamento de tenant.
- [x] Endpoints REST: `GET /api/v1/contacts/{contact_id}/memories` (listar memórias do contato), `POST /api/v1/contacts/{contact_id}/memories` (adicionar memória manualmente), `PATCH/PUT /api/v1/contacts/{contact_id}/memories/{memory_id}` (editar fato ou categoria), `DELETE /api/v1/contacts/{contact_id}/memories/{memory_id}` (remover fato individual).
- [x] Endpoint de expurgo LGPD: `DELETE /api/v1/contacts/{contact_id}/memories` que remove todos os fatos associados àquele contato naquele workspace.
- [x] Interface web no painel do operador exibindo a listagem de memórias de um contato, badges de categoria, opções de edição/exclusão e ação com confirmação para esquecimento/expurgo LGPD.
- [x] Testes de API e integração validando isolamento por workspace, permissões, paginação/listagem e o expurgo completo de dados do contato.
