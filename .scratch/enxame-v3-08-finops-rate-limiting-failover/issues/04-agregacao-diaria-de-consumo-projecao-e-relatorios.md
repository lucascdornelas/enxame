# 04: Agregação Diária de Consumo, Projeção e Exportação de Relatórios

**What to build:** Fornecer inteligência financeira e relatórios de custo transparentes por Workspace. Cria a tabela de consolidação diária de métricas de uso (`cost_cents`, `input_tokens`, `output_tokens`, `message_count`), agregando dados por dia, agente, canal e modelo. Disponibiliza endpoints para consulta do consumo consolidado no mês, cálculo do ritmo diário com estimativa de projeção até o fechamento do mês (run-rate), e exportação de faturamento detalhado em formatos CSV e JSON.

**Blocked by:** 01: Governança Orçamentária e Teto de Custos por Workspace

**Status:** ready-for-agent

- [ ] Nova tabela no banco de dados: `workspace_usage_aggregates` com campos `workspace_id`, `date`, `agent_id`, `channel_id`, `model_name`, `cost_cents`, `input_tokens`, `output_tokens`, `runs_count`, `messages_count`.
- [ ] Tarefa periódica (ou atualização sob demanda) consolidando os valores das execuções concluídas na tabela de agregados para consultas analíticas de alta performance.
- [ ] Endpoints analíticos na API FastAPI (`/api/v1/workspaces/{workspace_id}/finops`):
  - `GET /summary`: retorna gasto acumulado no mês atual, teto configurado, percentual de consumo e projeção linear até o último dia do mês.
  - `GET /breakdown`: distribuição de custos agrupada por agente, canal e modelo de LLM no período selecionado.
  - `GET /export`: download do extrato analítico em arquivo `.csv` ou `.json` com todas as execuções e valores detalhados para faturamento de clientes.
- [ ] Testes automatizados cobrindo a agregação diária de dados, o cálculo matemático da projeção mensal e a integridade das colunas do relatório CSV exportado.
