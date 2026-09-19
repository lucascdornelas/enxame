# 03: Matriz de Permissões RBAC e Enforce no Backend

**What to build:** Proteger todos os endpoints da API com autorização baseada em papéis (RBAC). A alçada de cada usuário dentro de um Workspace é governada por quatro papéis bem definidos (`admin`, `builder`, `operator`, `viewer`), garantindo que operadores de atendimento não possam alterar a topologia dos agentes nem ver segredos, que desenvolvedores não possam gerenciar membros nem faturamento, e que visualizadores tenham acesso estritamente somente-leitura.

**Blocked by:** 02: Autenticação JWT Desacoplada e Modelo de Usuários/Membros

**Status:** ready-for-agent

- [ ] Definição formal do Enum de Papéis (`WorkspaceRole`) e da matriz de permissões do Enxame:
  - `admin`: controle total do Workspace (gestão de membros, exclusão de entidades, configuração de canais e segredos).
  - `builder`: criação e edição de agentes, ferramentas, gatilhos, bases de conhecimento e blueprints.
  - `operator`: visualização e operação do Inbox (`/threads`), intervenção humana/handoff, envio de feedback e consulta de memórias de contatos (`/contacts`). Bloqueado para edição de topologia e leitura de chaves de API.
  - `viewer`: visualização em modo somente-leitura de painéis, topologia e relatórios. Bloqueado para qualquer mutação ou disparo de execuções.
- [ ] Fábrica de dependências de autorização FastAPI `RequireRole(*allowed_roles)` ou `RequirePermission(permission)`:
  - Intercepta requisições nos endpoints correspondentes.
  - Retorna HTTP 403 Forbidden com código de erro padronizado (`insufficient_permissions`) caso o papel do membro ativo não atenda ao requisito.
- [ ] Aplicação do controle de alçada em todos os roteadores da API (`/agents`, `/tools`, `/triggers`, `/channels`, `/threads`, `/runs`, `/knowledge-bases`).
- [ ] Testes automatizados cobrindo a matriz completa de papéis: verificando que cada um dos 4 papéis consegue acessar apenas os recursos permitidos e recebe 403 nos endpoints proibidos.
