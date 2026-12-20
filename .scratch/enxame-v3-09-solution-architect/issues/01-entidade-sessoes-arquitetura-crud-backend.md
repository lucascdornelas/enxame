# 01: Entidade de Sessões de Arquitetura, CRUD e Persistência no Backend

**What to build:** Permitir a persistência e gerenciamento de sessões de modelagem agêntica no banco de dados para cada Workspace. Desenvolvedores e administradores podem criar sessões de arquitetura, listar rascunhos em andamento, consultar detalhes com histórico de mensagens e o YAML atual, atualizar título/rascunho e excluir sessões descartadas. Todos os endpoints são governados pela alçada RBAC (`builder` e `admin`).

**Blocked by:** None (can start immediately)

**Status:** done

- [x] Migration Alembic criando a tabela `architect_sessions`:
  - `id` (UUID, PK), `workspace_id` (UUID, FK cascade), `user_id` (UUID, FK nullable, `SET NULL`), `title` (String), `messages` (JSONB com histórico de turnos), `draft_yaml` (Text nullable), timestamps de criação e atualização.
  - Nota: `user_id` usa `ON DELETE SET NULL` em vez de `CASCADE` — uma sessão pertence ao Workspace que está sendo desenhado, não ao usuário que a iniciou; excluir o usuário não deve apagar o rascunho. Justificado nos docstrings da migração, do `ArchitectSessionRow` e do modelo `ArchitectSession`.
- [x] Modelo de domínio `ArchitectSession` e entidade SQLAlchemy correspondente.
- [x] Repositório `ArchitectSessionRepository` com métodos: `create`, `get`, `list_for_workspace`, `update`, `delete`.
- [x] Endpoints REST na API (`/api/v1/architect/sessions`):
  - `GET /`: lista sessões de arquitetura do workspace ativo.
  - `POST /`: cria uma nova sessão com título inicial opcional.
  - `GET /{session_id}`: obtém a sessão com seu histórico de mensagens e draft YAML.
  - `PATCH /{session_id}`: atualiza título ou draft YAML da sessão.
  - `DELETE /{session_id}`: remove a sessão de arquitetura.
- [x] Controle de acesso RBAC com `RequireBuilderDep` em todas as rotas (garantindo bloqueio 403 para `operator` e `viewer`).
- [x] Testes unitários de repositório e de rotas cobrindo CRUD completo, isolamento por workspace e rejeição RBAC.
