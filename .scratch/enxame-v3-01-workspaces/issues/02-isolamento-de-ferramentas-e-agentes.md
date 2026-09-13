# 02: Isolamento de Ferramentas e Agentes por Workspace

**What to build:** Garantir que o cadastro, edição, listagem e delegação de Agentes e Ferramentas fiquem estritamente isolados no Workspace em que foram criados. Dois clientes/workspaces diferentes podem criar agentes com o mesmo nome sem colisão, e nenhum usuário do Workspace A consegue visualizar, alterar ou delegar tarefas para agentes do Workspace B.

**Blocked by:** 01: Entidade Workspace e Resolução de Contexto de Tenant na API

**Status:** ready-for-agent

- [ ] Adição da coluna `workspace_id` (chave estrangeira referenciando `workspaces.id`) nas tabelas `tools`, `agents`, `agent_tools` e `agent_subagents`.
- [ ] A restrição de unicidade do nome (`name`) passa a ser composta: `(workspace_id, name)` tanto em `tools` quanto em `agents`.
- [ ] Migration que associa todas as ferramentas e agentes existentes ao workspace `default`.
- [ ] Atualização dos repositórios de ferramentas e agentes (`ToolRepository`, `AgentRepository`) para receber o `workspace_id` e aplicar filtro mandatório em todas as queries.
- [ ] As rotas de API `/api/v1/tools` e `/api/v1/agents` passam a listar e operar apenas sobre ferramentas e agentes do Workspace ativo.
- [ ] Tentativas de acessar, editar ou excluir ferramentas e agentes pertencentes a outro workspace retornam `404 Not Found`.
- [ ] Validação na criação e delegação de subagentes: um agente só pode anexar ferramentas e subagentes pertencentes ao seu próprio Workspace.
- [ ] Testes de isolamento cobrindo criação com mesmo nome em workspaces distintos e tentativa de acesso cruzado retornando 404.
