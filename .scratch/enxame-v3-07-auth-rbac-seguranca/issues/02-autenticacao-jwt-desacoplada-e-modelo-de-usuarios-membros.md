# 02: Autenticação JWT Desacoplada e Modelo de Usuários/Membros

**What to build:** Estabelecer a infraestrutura de identidade e autenticação de usuários no Enxame, desenhada de forma desacoplada para funcionar tanto localmente (home-server com senhas criptografadas e JWT assinado localmente) quanto integrada a provedores na nuvem como Supabase Auth ou Firebase no futuro. Permite que usuários realizem cadastro, façam login com e-mail/senha, recebam um token JWT e autentiquem requisições na API e na interface web, mantendo suporte ao modo de desenvolvimento sem autenticação (`AUTH_DISABLED=true`).

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Modelos de banco de dados com chave primária UUID para interoperabilidade futura com Supabase/Firebase:
  - Tabela `users`: `id` (UUID), `email` (único), `hashed_password` (nullable para autenticações federadas), `name`, `avatar_url`, `created_at`.
  - Tabela `workspace_memberships`: `id` (UUID), `user_id` (FK cascade), `workspace_id` (FK cascade), `role` (`admin`, `builder`, `operator`, `viewer`), com restrição de unicidade em `(user_id, workspace_id)`.
- [ ] Módulo validador de JWT agnóstico na API FastAPI:
  - Valida tokens JWT via segredo compartilhado local (`JWT_SECRET`) ou compatível com o segredo/JWKS do Supabase (`SUPABASE_JWT_SECRET`).
  - Extrai as claims padrão (`sub` como user UUID, `email`).
- [ ] Dependência de segurança FastAPI `CurrentMemberDep`:
  - Extrai o token do cabeçalho `Authorization: Bearer <token>`, valida a sessão do usuário e resolve o papel ativo no workspace solicitado pelo cabeçalho `X-Workspace-ID`.
  - Quando a variável de ambiente `AUTH_DISABLED=true` estiver ativa, injeta automaticamente um usuário de desenvolvimento padrão com papel `admin`, preservando a compatibilidade de scripts e testes existentes.
- [ ] Endpoints de autenticação na API: `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`.
- [ ] Tela de Login e Registro no frontend web com formulário e armazenamento de sessão JWT no cliente.
- [ ] Testes de integração cobrindo o fluxo de registro, login, emissão de JWT, validação de cabeçalhos e o comportamento de fallback quando `AUTH_DISABLED=true`.
