# 03: Seletor e Gerenciador de Workspaces na UI (WorkspaceSwitcher)

**What to build:** Permitir que operadores visualizem o Workspace atualmente ativo no topo da Sidebar, alternem de tenant com 1 clique através de um dropdown integrado e criem novos Workspaces atômicos diretamente pela interface gráfica, com propagação automática de contexto via cookie e header `X-Workspace-ID` no proxy da API.

**Blocked by:** 02: Sidebar de Navegação Moderna (AppSidebar) e Layout Responsivo

**Status:** completed

- [x] Componente `WorkspaceSwitcher` posicionado no topo da `AppSidebar`, exibindo o nome e slug do workspace ativo atual.
- [x] Consulta e listagem dos workspaces disponíveis via chamada ao endpoint `GET /api/v1/workspaces`.
- [x] Alternância de inquilino: ao selecionar um workspace na lista, o identificador é persistido em cookie seguro (`enxame_workspace_id`) e a página é recarregada para atualizar todos os dados visíveis no escopo do novo tenant.
- [x] O Route Handler de proxy da API (`apps/web/src/app/api/[...proxy]/route.ts`) lê o cookie `enxame_workspace_id` e injeta o header `X-Workspace-ID` em todas as requisições repassadas ao FastAPI.
- [x] Diálogo modal "Novo Workspace" com formulário validado para cadastrar `name` e `slug`. Ao submeter com sucesso (`POST /api/v1/workspaces`), o novo workspace é ativado imediatamente na interface.
- [x] Tratamento gracioso para quando nenhum cookie existir, operando transparentemente sobre o workspace `default`.
- [x] Testes de integração e unitários cobrindo o comportamento do `WorkspaceSwitcher`, a injeção do cabeçalho no proxy e a criação de novo workspace.
