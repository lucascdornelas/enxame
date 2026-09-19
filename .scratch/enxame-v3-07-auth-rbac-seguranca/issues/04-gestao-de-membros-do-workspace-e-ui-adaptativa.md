# 04: Gestão de Membros do Workspace e UI Adaptativa por Papel

**What to build:** Entregar o painel de gestão de membros do Workspace na interface web e adaptar a experiência visual do usuário conforme seu papel ativo. Administradores podem visualizar a lista de colaboradores, convidar novos membros por e-mail, atribuir e alterar papéis (`admin`, `builder`, `operator`, `viewer`) e remover membros. A navegação (Sidebar) e os botões de ação (criar, editar, deletar) ocultam ou desabilitam dinamicamente itens aos quais o usuário logado não possui permissão de acesso.

**Blocked by:** 02: Autenticação JWT Desacoplada e Modelo de Usuários/Membros, 03: Matriz de Permissões RBAC e Enforce no Backend

**Status:** ready-for-agent

- [ ] Endpoints de membros do workspace na API (`/api/v1/workspaces/{workspace_id}/members`):
  - `GET /`: lista membros ativos do workspace com nome, e-mail e papel.
  - `POST /invite`: convida um usuário por e-mail com papel inicial (gera vínculo de membresia).
  - `PATCH /{member_id}`: atualiza o papel do membro (restrito a `admin`).
  - `DELETE /{member_id}`: revoga o acesso do membro ao workspace (com proteção contra auto-remoção do último administrador).
- [ ] Nova tela ou aba `/settings/members` na interface web:
  - Tabela com listagem de colaboradores e seus papéis atuais.
  - Modal para convidar novo membro informando e-mail e selecionando o papel (`builder`, `operator`, `viewer`).
  - Ações contextuais de alteração de papel e revogação de acesso (visíveis apenas para administradores).
- [ ] UI Adaptativa baseada no papel ativo:
  - Hook React `useCurrentMember()` fornecendo o papel do usuário no workspace selecionado.
  - Adaptação da Sidebar: operadores visualizam prioritariamente o Inbox (`/threads`) e Contatos (`/contacts`), com abas administrativas ocultadas ou sinalizadas como restritas.
  - Desabilitação ou ocultação seletiva de botões de exclusão, edição de prompts e visualização de segredos para usuários sem privilégios de `admin` ou `builder`.
- [ ] Testes de UI validando a renderização adaptativa da Sidebar e a operação completa de convite e alteração de papéis na tela de membros.
