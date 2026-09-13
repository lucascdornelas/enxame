# 04: Isolamento de Gatilhos, Execuções (Runs) e Contexto nos Workers Celery

**What to build:** Isolar o agendamento de gatilhos e a execução de tarefas assíncronas no Celery por Workspace. O envelope de cada task deve transportar o `workspace_id`, garantindo que o worker execute o grafo e grave a timeline de passos (`run_steps`) no contexto correto, e que a visualização de histórico e consumo de custos respeite os limites do Workspace.

**Blocked by:** 02: Isolamento de Ferramentas e Agentes por Workspace, 03: Isolamento de Bases de Conhecimento e Particionamento no pgvector

**Status:** ready-for-agent

- [ ] Adição da coluna `workspace_id` nas tabelas `triggers`, `runs`, `run_steps` e `agent_cost_caps`.
- [ ] Migration associando todos os gatilhos, execuções e histórico existente ao workspace `default`.
- [ ] Atualização dos payloads das tasks Celery (`execute_run`, `ingest_document`, `tick`) para incluir o `workspace_id`.
- [ ] O executor do agente (`run_executor`) instancia o grafo LangGraph injetando o `workspace_id` no estado de execução, garantindo que o despacho de ferramentas e consultas a bases acessem apenas o tenant correto.
- [ ] As rotas de API `/api/v1/runs`, `/api/v1/triggers` e `/api/v1/stats` aplicam filtro mandatório de `workspace_id`.
- [ ] A verificação de teto de custo por agente (`cost_ceiling`) passa a computar o acumulado financeiro no escopo do Workspace.
- [ ] Testes de execução de run via Celery em dois workspaces distintos, validando a integridade do isolamento assíncrono.
