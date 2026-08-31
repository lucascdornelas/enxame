# 01: Endpoint e grafo básico da topologia

**What to build:** `GET /topology` no ar, montando o grafo a partir de `AgentRepository.list()`
e `TriggerRepository.list()` (sem query nova nos repositórios), e uma página `/topology` nova
que renderiza esse grafo completo — nós de agente com contagem de ferramentas/bases/subagentes,
nós de gatilho externo, arestas de Gatilho→Agente, Delegação e Encadeamento (estilos visuais
distintos entre as duas), layout automático em camadas via dagre, zoom/pan, agente órfão visível
como nó isolado. Clique num nó ainda não faz nada — isso é o ticket 02. Item de navegação novo
apontando para a página.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `GET /topology` retorna `TopologyOut` com um nó por agente (`id, name, status, provider,
      model, tool_count, knowledge_base_count, subagent_count`) e um nó por gatilho externo
      (`cron`/`webhook`/`manual`)
- [ ] Gatilhos `agent_completion` não geram nó — viram aresta `kind: "chaining"` direta entre
      os dois agentes (`source_agent_id → agent_id`)
- [ ] Arestas de Delegação (`agent_subagents`, coordenador → subagente) aparecem com
      `kind: "delegation"`
- [ ] Um ciclo de Encadeamento (A→B→A) não quebra a resposta
- [ ] Um agente sem nenhuma aresta em qualquer direção ainda aparece em `nodes`
- [ ] Teste unitário (double de sessão fake, no padrão de `test_api_agent_routes.py`) cobrindo
      a montagem acima
- [ ] Teste de integração (Postgres real, no padrão de `test_api_agents.py`) confirmando a
      resposta contra um cenário cadastrado de verdade, incluindo o ciclo de encadeamento
- [ ] `lib/topology.ts` transforma `TopologyOut` em nós/arestas do React Flow e calcula posições
      via dagre (layout em camadas), com teste em `lib/topology.test.ts` (vitest, sem
      renderizador, no padrão de `runs.test.ts`)
- [ ] Página `/topology` (server component, `export const dynamic = "force-dynamic"`) busca
      `api.topology()` e repassa para um componente cliente que renderiza o grafo, com zoom/pan
      funcionando
- [ ] Arestas de Delegação e Encadeamento têm estilos visuais distintos (ex.: sólida vs.
      tracejada)
- [ ] Item de navegação novo apontando para `/topology`
- [ ] Strings da página em `en-US.json` e `pt-BR.json`
