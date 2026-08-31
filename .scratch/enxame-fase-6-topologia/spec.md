Status: ready-for-agent

# Fase 6 — Topologia

## Problem Statement

Depois da fase 5, o enxame tem um modelo rico de conexões entre suas entidades — gatilhos que
disparam agentes, agentes que delegam a subagentes, agentes que encadeiam a outros agentes ao
concluir, agentes que usam ferramentas e bases de conhecimento — mas nenhuma tela mostra esse
conjunto de conexões de uma vez. Cada entidade só existe isolada na sua própria página de
cadastro (`/agents`, `/tools`, `/triggers`, `/knowledge-bases`), e a única visão relacional que
existe é a timeline de uma *execução* já concluída (`/runs/[id]`), que mostra o que aconteceu
numa chamada específica — não como o sistema está *cabeado* agora. Para entender "quem dispara
quem" ou "esse agente está conectado a alguma coisa?" hoje é preciso navegar formulário por
formulário e montar o quadro na cabeça.

## Solution

Uma página nova e somente-leitura, `/topology`, que desenha um grafo da configuração atual do
enxame: gatilhos externos apontando para os agentes que disparam, agentes conectados a outros
agentes por Delegação ou por Encadeamento, e um indicador de contagem em cada agente para as
ferramentas e bases de conhecimento que ele usa (sem virar nó próprio no grafo, para não poluir
a visão). Layout calculado automaticamente em camadas, clique num nó abre um painel resumido
com um botão para focar na vizinhança direta daquele nó e um link para a página de edição
completa. Sem atualização em tempo real nesta fase — o grafo reflete o estado no momento em que
a página foi carregada.

## User Stories

1. Como operador do enxame, quero uma página dedicada de topologia, para enxergar de uma vez
   como agentes, gatilhos e delegações estão conectados sem abrir formulário por formulário.
2. Como operador, quero ver cada gatilho externo (cron, webhook, manual) como uma aresta
   apontando para o agente que ele dispara, para saber o que aciona cada agente.
3. Como operador, quero ver a Delegação (coordenador → subagente) como uma aresta própria no
   grafo, para enxergar a hierarquia de coordenação sem abrir o formulário de cada agente.
4. Como operador, quero ver o Encadeamento (`agent_completion`) como uma aresta visualmente
   distinta da Delegação, para não confundir "A delega a B dentro de uma execução" com "A
   dispara B ao terminar".
5. Como operador, quero que arestas de Encadeamento continuem aparecendo mesmo quando fecham um
   ciclo (A → B → A), para que a topologia não minta sobre um loop que o próprio sistema permite
   por design.
6. Como operador, quero ver quantas ferramentas e bases de conhecimento cada agente usa como um
   indicador no próprio nó do agente, para ter esse contexto sem que o grafo fique poluído com
   um nó por ferramenta.
7. Como operador, quero que um agente sem nenhuma conexão (sem gatilho, sem delegação, sem
   encadeamento) ainda apareça como um nó isolado no grafo, para notar agentes cadastrados e
   esquecidos.
8. Como operador, quero clicar num nó e ver um painel resumido sem sair da tela do grafo, para
   inspecionar rapidamente sem perder o contexto visual da topologia.
9. Como operador, quero que o painel resumido de um agente traga nome, status
   (ativo/pausado/arquivado), provedor/modelo, contagem de ferramentas e bases de conhecimento,
   e a lista de subagentes, para não precisar abrir a página de edição só para conferir isso.
10. Como operador, quero um botão "focar aqui" no painel, que recorta a visão para mostrar só
    aquele nó e seus vizinhos diretos, para investigar a vizinhança de um agente específico em
    um swarm grande sem perder a visão geral (que continua acessível a partir dela).
11. Como operador, quero um link no painel para a página de edição completa daquela entidade,
    para poder agir sobre o que encontrei na topologia sem precisar procurar de novo pela lista.
12. Como operador, quero que o grafo calcule o layout automaticamente (sem eu precisar arrastar
    nós), para que a tela já seja útil na primeira visita, sem configuração.
13. Como operador, quero poder dar zoom e pan no grafo, para navegar confortavelmente à medida
    que o número de agentes cresce.
14. Como operador, quero que a topologia mostre o estado atual das entidades ao carregar a
    página (agente ativo/pausado/arquivado, gatilho habilitado/desabilitado), para que a leitura
    visual já traga esse contexto sem precisar abrir cada painel.
15. Como operador, entendo que a topologia não atualiza sozinha enquanto a página está aberta
    nesta fase — preciso recarregar para ver mudanças recentes — e aceito essa limitação em troca
    de uma primeira versão mais simples.
16. Como operador, não posso editar nenhuma conexão a partir do grafo nesta fase — toda edição
    continua acontecendo nos formulários já existentes — para que a v1 não precise resolver
    drag-to-connect e validação inline.

## Implementation Decisions

**Backend**

- Novo router `routes/topology.py`, no padrão de `routes/stats.py`: uma única rota
  `GET /topology`, sem paginação, sem parâmetros de filtro nesta fase.
- A montagem reaproveita `AgentRepository.list(include_archived=True)` — que já carrega
  `tools`, `knowledge_bases` e `subagents` por linha via `_agent_load()`, sem query adicional —
  e `TriggerRepository.list()` para os gatilhos. Nenhuma query nova precisa ser escrita nos
  repositórios; a montagem do grafo (nós + arestas) acontece em Python na rota, no mesmo
  estilo de assembly explícito que `agents.py:_out()` e `stats.py` já usam — sem
  `from_attributes`/passthrough de ORM.
- Novo schema `TopologyOut` em `schemas.py`, seguindo o estilo plano da casa (`BaseModel`, ids
  como `str`, listas explícitas):
  - `nodes: list[TopologyNode]` — um por Agente e um por Gatilho externo (cron/webhook/manual).
    Cada nó de agente carrega `id, name, status, provider, model, tool_count, knowledge_base_count,
    subagent_count`. Cada nó de gatilho carrega `id, type, enabled` e, se `cron`, a expressão.
  - `edges: list[TopologyEdge]` — `{from_id, to_id, kind}`, onde `kind` é
    `"trigger" | "delegation" | "chaining"`. Arestas de `trigger` saem de um nó de Gatilho para
    um nó de Agente; `delegation` e `chaining` são sempre Agente → Agente.
  - Gatilhos do tipo `agent_completion` **não** geram um nó de Gatilho — a linha em `triggers`
    existe no banco, mas na topologia ela vira diretamente uma aresta `chaining` entre os dois
    agentes (`source_agent_id → agent_id`), porque é essa relação — não o registro do
    gatilho em si — que o usuário quer enxergar. Gatilhos `cron`/`webhook`/`manual` continuam
    aparecendo como nó, porque não têm um agente de origem — são pontos de entrada externos.
  - Um agente sem nenhuma aresta ainda aparece em `nodes` (órfão visível, User Story 7).
- Sem autenticação/autorização nova: mesma exposição que as demais rotas de leitura hoje têm
  (a fase 7, de autenticação, é item separado).

**Frontend**

- Dependências novas: `@xyflow/react` (React Flow) e `dagre` (ou `@dagrejs/dagre`) para o
  cálculo de layout em camadas. Nenhuma outra lib de grafo entra em cortesia.
- `lib/topology.ts` (módulo puro, sem JSX): recebe o `TopologyOut` da API e produz
  `{ nodes, edges }` no formato do React Flow, aplicando o layout em camadas via dagre
  (posição calculada a cada carregamento, nunca persistida). Inclui uma função pura de recorte
  de vizinhança (`focusNeighborhood(graph, nodeId)`) que filtra nós/arestas para o nó focado e
  seus vizinhos diretos — usada pelo botão "focar aqui". Arestas `delegation` e `chaining`
  recebem estilos visuais distintos (ex.: sólida vs. tracejada) resolvidos neste módulo, não
  inline no componente.
- `app/topology/page.tsx`: server component assíncrono, `export const dynamic =
  "force-dynamic"`, busca `api.topology()` (novo método em `lib/api.ts`, mesmo padrão de
  `api.overview()`), trata falha com `<ApiFailure>` como as páginas existentes, e repassa os
  dados para um componente cliente.
- `topology-graph.tsx` (`"use client"`): renderiza o React Flow usando os nós/arestas já
  prontos de `lib/topology.ts`; mantém dois estados de visão — geral (tudo) e foco (resultado de
  `focusNeighborhood`) — trocados pelo botão do painel; não contém lógica de transformação
  própria, só orquestra estado de UI (nó selecionado, view atual) e delega o resto ao módulo
  puro. Clique num nó abre o painel resumido (`topology-panel.tsx`) com os campos da User Story
  9, o botão "focar aqui" e um link (`<Link>`) para `/agents/[id]` ou a página de edição
  correspondente ao tipo do nó.
- Strings novas em `i18n/en-US.json` e `pt-BR.json` para o título da página, rótulos do painel,
  rótulos das arestas (Delegação/Encadeamento) e o botão "focar aqui" / "ver tudo".
- Item de navegação novo apontando para `/topology`, ao lado dos já existentes.

## Testing Decisions

Testes cobrem comportamento observável, não detalhe de implementação — mesma régua já usada no
resto do repo (ver docstring de `runs.test.ts`: lógica é tirada do componente justamente para
ficar testável sem renderizador).

**Backend**

- `tests/unit/test_api_topology_routes.py` (double de sessão fake, como
  `test_api_agent_routes.py`): cobre a montagem de `TopologyOut` — contagens corretas de
  ferramentas/bases/subagentes num nó de agente, aresta `chaining` construída a partir de um
  gatilho `agent_completion` (sem gerar nó de gatilho), aresta `trigger` construída a partir de
  um gatilho `cron`/`webhook`/`manual` (gerando nó), agente sem nenhuma aresta ainda aparecendo
  em `nodes`, e um ciclo de encadeamento (A→B→A) não quebrando a resposta.
- `tests/integration/test_api_topology.py` (Postgres real, como `test_api_agents.py`): sobe um
  cenário com agentes, subagentes, gatilhos de cada tipo e um encadeamento cíclico cadastrados
  de verdade, chama `GET /topology` e confere que a resposta bate com o que foi cadastrado.

**Frontend**

- `lib/topology.test.ts` (vitest, sem renderizador, no padrão de `runs.test.ts`): testa a
  transformação de `TopologyOut` em nós/arestas do React Flow, o cálculo de layout em camadas
  (posições relativas corretas, não pixels exatos), e `focusNeighborhood` isoladamente (dado um
  grafo e um id, retorna só o nó e seus vizinhos diretos — incluindo o caso de um nó sem
  vizinhos, que deve retornar só ele mesmo).
- Sem teste de render para `topology-graph.tsx`/`topology-panel.tsx`: o repo não tem nenhum
  teste `.test.tsx` hoje (10 arquivos `.test.ts`, zero de componente) — mantém a mesma régua.

## Out of Scope

- Atualização em tempo real (push via SSE) do grafo — fica para uma fase futura, quando o modo
  "ao vivo" (grafo acendendo durante uma execução) for pedido de verdade.
- Edição a partir do grafo (drag-to-connect, criar/alterar cadastro pela topologia) — toda
  edição continua pelos formulários existentes.
- Busca e filtro (por nome, por tipo de entidade) — adiado até o volume real de agentes/
  ferramentas justificar.
- Posição de nó salva manualmente — o layout é sempre recalculado automaticamente; não há
  onde persistir posição nesta fase.
- Ferramentas e Bases de Conhecimento como nós completos no grafo — permanecem como indicador
  de contagem no nó do agente.
- Qualquer mecanismo de autenticação/controle de acesso à página — é o assunto da fase 7,
  tratado como esforço separado.

## Further Notes

- Vocabulário desta fase já registrado em `CONTEXT.md`: **Topologia** (a visão desta fase) e
  **Execução** (o que já existe na timeline de uma run, para não confundir as duas). O spec usa
  **Delegação** e **Encadeamento** como já definidos em
  `docs/superpowers/specs/2026-08-09-enxame-design.md` (§5.2.1 e §5.2.2) — não são termos novos
  desta fase, só a primeira vez que aparecem lado a lado numa mesma tela.
- Esta é a primeira fase do projeto que introduz uma biblioteca de grafo/diagramação no
  frontend (nenhuma existia antes) — vale conferir o tamanho do bundle resultante ao revisar a
  implementação, já que o restante do frontend é deliberadamente enxuto em dependências.
- A vizinhança de um nó (User Story 10) é resultado de "focar aqui" a partir do painel; não é
  uma rota separada nem exige escolher o agente antes de entrar na página — o ponto de entrada
  é sempre a visão geral.
