# enxame — Fase 5: Multi-agente e redesenho da interface — Plano de Implementação

> **Para trabalhadores agênticos:** SUB-SKILL OBRIGATÓRIA: use `superpowers:subagent-driven-development` (recomendado) ou `superpowers:executing-plans` para implementar este plano tarefa a tarefa. Os passos usam sintaxe de checkbox (`- [ ]`) para rastreamento.

**Referência:** `docs/superpowers/specs/2026-08-09-enxame-design.md`, §3.5.1–§3.5.4, §4.3, §4.6, §5.2, §5.6, §8.1.
Entregas **F5.1 a F5.4**, mais um ponto novo pedido nesta conversa: **usabilidade e redesenho com shadcn/ui**.

**Branch:** `feat/fase-5`.

---

## Contexto

A delegação é o motivo pelo qual o LangGraph foi adotado na Fase 1. A §8.1 diz isso sem rodeio: *"a arquitetura a suporta desde o início, mas a capacidade só é exercitada com o restante em operação"*. O restante está em operação. Esta é a fase que cobra a aposta.

O terreno já está preparado, de propósito, em três lugares:

| Já existe | Onde |
| --- | --- |
| Coluna `run_steps.parent_step_id`, com `ON DELETE CASCADE` | `db/models.py:327` |
| `StepType.DELEGATION` e `StepType.DELEGATION_RESULT` | `domain/events.py:15` |
| Docstring dizendo que o nó falta e por que o nó `model` tem esse nome | `graph/builder.py:3` |

O que **não** existe: a tabela `agent_subagents`, a ferramenta sintética `delegate_to_<alias>`, o caminho que grava um passo debaixo de outro, e qualquer tela que mostre isso.

**O segundo ponto é usabilidade.** A Fase 4 disse por escrito que *"a interface não muda de forma"* — traduziu textos e acrescentou botões, mantendo a estética mínima da Fase 1. O custo apareceu: confirmações são `window.confirm` do browser (`timeline.tsx:88`, os quatro `*-actions.tsx`), todo `<select>` é nativo, erro é um `<p role="alert">` vermelho, e não há tema escuro escolhível — só o que o sistema operacional impuser. As telas são 2.700 linhas de Tailwind cru sem uma única primitiva compartilhada: `src/components/` tem **um** arquivo, `api-failure.tsx`.

**E a Fase 4 nunca foi verificada ao vivo.** `docs/2026-08-14-fase-4-construcao.md` abre dizendo isso e lista nove itens não observados — a migração `0005` que nenhum Postgres viu, os 114 testes de integração que não rodaram, o teto de custo que nunca pausou um agente. A Fase 5 mexe em migração, em links de agente e na timeline: exatamente o terreno que a `0005` e o CRUD tocaram sem ninguém olhar. Construir por cima disso é empilhar não-observado sobre não-observado.

---

## Escopo

**Dentro:** F5.1 a F5.4; o roteiro de verificação pendente da Fase 4 como Bloco 0; migração para shadcn/ui com redesenho das sete telas; seletor de tema claro/escuro.

**Fora, com motivo:**

| Item | Por quê |
| --- | --- |
| Profundidade de delegação > 1 | §4.3 a proíbe. Sem o limite a expansão de contexto e custo é combinatória (P4) |
| jsdom + Testing Library | **Decidido nesta conversa.** A disciplina atual — lógica em `lib/`, testada lá — cobre o redesenho: `nestSteps` e a validação de alias são funções puras. Ver D7 |
| `next-themes` | O seletor de locale já resolve o mesmo problema com cookie e server action. Ver D5 |
| Versionamento de configuração de agente | Continua valendo a D3 da Fase 4: editar sem versionar. Subagentes herdam a mesma dívida |
| Autenticação e segredos cifrados | Continuam condicionados ao dia em que a instância deixar de ser local |

**Pendência herdada, já resolvida:** o proxy Next não exportava `PATCH`, então Next respondia 405 antes de o handler rodar e **toda** edição parcial da interface — arquivar agente, editar ferramenta, ligar gatilho, renomear base — morria no container do web. Corrigido em `7ffae23`, na `feat/fase-4`.

---

## Decisões a fechar antes de implementar

### D1 — Como um passo de subagente aprende quem é o pai

`parent_step_id` é o **id** da linha do passo de delegação. Mas o runtime não conhece ids: `_next_ordinal` calcula o ordinal dentro do próprio `INSERT` (`db/repositories.py:586`), e `add_step` devolve só o ordinal (`db_run_store.py:82`). Nada no runtime tem a chave do pai na mão quando o filho é emitido.

**Recomendação:**

1. `AgentEvent` ganha `parent_ref: str | None` — o `tool_use_id` da chamada de delegação que produziu este passo. É um correlacionador que o runtime **já tem**, pelo mesmo mecanismo que `_search_calls` usa em `langgraph_runtime.py:119`.
2. `RunStore.add_step` passa a devolver `(ordinal, id)`.
3. O executor guarda `dict[str, UUID]` de `tool_use_id` → id do passo, e passa `parent_step_id` ao gravar os filhos.
4. `AgentEvent` ganha `id: UUID | None`, carimbado pelo executor junto de `ordinal` antes de publicar — a timeline precisa da identidade durável para aninhar, e o ordinal continua sendo a chave de ordenação e de deduplicação que `mergeStep` já usa.

O ordinal segue calculado dentro do `INSERT`. Nada aqui reintroduz o read-then-write que `_next_ordinal` existe para evitar.

### D2 — Delegação como ferramenta, não como nó

A §3.5.2 desenha um nó `delegate` ao lado de `tools`, e a §3.5.1 põe `delegations` no estado. Implementar assim significa: uma aresta condicional que separa chamadas por tipo, um segundo nó que refaz execução, captura de erro e tradução de resultado, e um campo de estado que existe só para transportar o que uma `ToolMessage` já transporta.

**Recomendação: `delegate_to_<alias>` é um `StructuredTool` como `search_knowledge_base` é** (`graph/knowledge_tool.py`), executado pelo `ToolNode` que já existe. Ganha-se de graça: o laço de tool-calling, a execução em paralelo de várias delegações na mesma resposta, e o contrato de erro (`ERROR_PREFIX`, nunca exceção) que `graph/tools.py` já estabeleceu.

**Isto é um desvio deliberado da spec, e vai escrito no docstring do módulo** — no padrão das duas divergências que a Fase 4 registrou. A topologia observável não muda: o modelo vê uma ferramenta, o operador vê um passo `delegation`. `AgentState.delegations` não é criado.

### D3 — `delegate_to_` é prefixo reservado

`RESERVED_TOOL_NAMES` (`domain/models.py:198`) hoje protege um nome exato. Uma ferramenta cadastrada como `delegate_to_pesquisa` seria vinculada ao lado da sintética de mesmo nome — duas ferramentas, um nome, e a chamada resolve para a que a biblioteca alcançar primeiro.

**Recomendação:** validador de `Tool.name` recusa também qualquer nome com o prefixo `delegate_to_`, com a mesma frase e no mesmo ponto (cadastro, onde ainda dá para renomear).

### D4 — Onde a profundidade 1 é validada

**Recomendação: no cadastro, e de novo na construção do grafo.** No cadastro porque é onde a §4.3 manda e onde o operador pode corrigir; no `build_graph` como asserção, porque um coordenador montado a partir de uma linha escrita antes da regra é um custo combinatório que ninguém pediu. A validação de cadastro é: **o agente escolhido como subagente não pode ele próprio ter subagentes**, e **um agente que já é subagente de alguém não pode receber subagentes**. As duas metades, porque as duas ordens de edição existem.

Limites, como constantes de domínio ao lado de `MEMORY_MAX_CHARS`, não como variável de ambiente: `MAX_SUBAGENTS = 5` e `MAX_DELEGATION_DEPTH = 1`. A §7 fixa os dois números; um teto configurável seria um convite a subi-lo sem ler o motivo.

### D5 — Tema em cookie, `.dark` por classe

**Decidido nesta conversa.** shadcn escreve tokens sob `:root` e `.dark`; o app hoje só tem `@media (prefers-color-scheme: dark)` em `globals.css:15`, sem escolha possível.

`NEXT_THEME` em cookie (`light` | `dark` | `system`), server action gravando e `revalidatePath`, classe aplicada no `<html>` do `layout.tsx` — exatamente o desenho de `i18n/locale.ts` + `i18n/switcher.tsx`, que já resolveu esse problema uma vez. `system` não escreve classe e deixa a media query decidir, então os três estados são cobertos sem `next-themes` e sem flash: a classe sai do servidor.

### D6 — shadcn com o alias que este projeto tem

O `tsconfig.json` mapeia `@/*` para `./src/*`, não para `./*`. O `components.json` precisa dizer isso explicitamente (`aliases.components: "@/components"`, `aliases.ui: "@/components/ui"`, `aliases.utils: "@/lib/utils"`, `tailwind.css: "src/app/globals.css"`).

Dependências que entram: `class-variance-authority`, `clsx`, `tailwind-merge`, `lucide-react`, `tw-animate-css` e as primitivas Radix de cada componente. O web hoje depende de `next` e `react` e nada mais — **isto é um aumento real de superfície, e é o preço da decisão.** O `Dockerfile` não muda (`npm ci` lê o lockfile), mas o `package-lock.json` tem de ir no commit ou a imagem não constrói.

### D7 — O redesenho não traz jsdom

**Decidido nesta conversa.** `vitest.config.mts` continua `environment: "node"` e `include: ["src/**/*.test.ts"]` — nota: `.ts`, não `.tsx`, então componente nenhum é coletado hoje. O que protege o redesenho é `tsc --noEmit`, `eslint`, `next build`, a paridade de dicionários, e o roteiro ao vivo. O que **precisa** de teste vai para `lib/`, onde há suíte: `nestSteps` em `lib/runs.ts` e a validação de subagentes em `lib/forms.ts`.

### D8 — Subagente que falha não derruba a execução

A §5.6 já decidiu: *"o nó `delegate` retorna o erro ou o resultado parcial ao coordenador, que decide o curso"*. Com a D2 isso é o contrato que `graph/tools.py` e `knowledge_tool.py:86` já cumprem — a falha atravessa como texto com `ERROR_PREFIX`, nunca como exceção. Um subagente que estoura o **próprio** `max_iterations` devolve o texto parcial mais uma linha dizendo que estourou; não propaga `IterationLimitExceeded`, que encerraria a execução do coordenador como `exhausted`.

### D9 — Custo do subagente, e com qual preço

A §5.2 diz que o custo da delegação é *"somado à execução do coordenador"*. Só que `accumulate_usage` recebe o modelo do **coordenador** (`db_run_store.py:92`), e um subagente pode rodar em outro modelo — somar tokens de um Haiku pelo preço de um Sonnet é uma fatura inventada.

**Recomendação:** `AgentEvent` ganha `model: str | None`; os eventos vindos do subagente o preenchem, e o executor usa `event.model or agent.model`. Uma linha no executor, e o total do mês continua sendo o que o provedor cobrou.

---

## Bloco 0 — Fechar a Fase 4 antes de abrir a Fase 5

*Nenhuma linha da Fase 5 antes deste bloco.*

- [x] **Task 0 — Commitar a pendência e abrir a fase.** A correção do `PATCH` no proxy saiu em `7ffae23`, na `feat/fase-4`. Branch `feat/fase-5` aberta e este plano versionado.

- [x] **Task 1 — `archived` no domínio (defeito, TDD).** Feito em `38acbf3`.
  `domain/models.py:329` declara `status: Literal["active", "paused"]`. `to_agent` passa `status=row.status` (`db/repositories.py:109`), e `DbRunStore.load` chama `to_agent` (`db_run_store.py:72`). **Uma execução já enfileirada para um agente que foi arquivado depois levanta `ValidationError` do Pydantic** em vez da recusa limpa — e o ramo de `run_executor.py:150` que `refusal_for` existe para servir é inalcançável pelo worker: `to_agent` nunca consegue produzir um agente `archived`.
  Teste que falha primeiro: `to_agent` de uma linha arquivada devolve um `Agent`, e o executor a recusa com `agent_archived`. Correção: o `Literal` ganha `"archived"`. `trigger_firing.py` não é afetado — ele trabalha sobre a linha, não sobre o domínio.

- [x] **Task 2 — Rodar o roteiro da Fase 4.** Onze dos treze itens, registrados em
  `docs/2026-08-15-fase-4-verificacao.md`. Achou três defeitos ao vivo, todos corrigidos com
  teste antes: o cancelamento sobrescrito por um worker morrendo (`3d918e7`), o tracing inerte
  por desacordo de versão entre SDK e servidor (`4aefbce`), e o catálogo oferecendo um modelo que
  a chave não alcança (`d3922d9`).

- [x] **Task 2b — Os dois itens que sobraram.** Feito em 29/08/2026, registrado em
  `docs/2026-08-15-fase-5-verificacao.md`. Item 4 fechado percorrendo as sete telas (já
  redesenhadas) nos três temas e nos dois idiomas. Item 13 (reconexão do `EventSource`) fechado
  reiniciando o container `api` com uma timeline aberta: a aba de rede mostra `503` seguido de
  `200` no mesmo `/api/stream/<run_id>`, e a timeline terminou completa.

*Demonstrável ao fim do bloco:* a Fase 4 tem documento de verificação, e a Fase 5 começa sobre chão observado.

---

## Bloco A — Fundação de design

Antes das telas e muito antes de F5.3: a timeline aninhada é interface nova, e construí-la no Tailwind cru para reescrevê-la duas tarefas depois é fazer o mesmo trabalho duas vezes.

- [x] **Task 3 — Instalar shadcn.** Feito em `d4c7345`, base `radix` com preset `nova` (Lucide + Geist, as fontes que o `layout.tsx` já carregava). Duas correções ao que o CLI escreveu: ele se pôs em `dependencies`, e deixou `--font-sans: var(--font-sans)`, auto-referente. `npx shadcn@latest init` em `apps/web`, com o `components.json` da D6. Confere: `src/lib/utils.ts` com `cn`, `package-lock.json` atualizado, `npm ci` limpo, `next build` verde, `eslint` sem queixa sobre `src/components/ui/`.

- [x] **Task 4 — Camada de tokens em `globals.css`.** Feito em `f91c9e5`. O CLI já escreveu `:root` e `.dark` com `--background`/`--foreground` preservados; o que faltou foi o estado *sistema*, que ele removeu — tanto o bloco de tokens quanto o `@custom-variant dark` ganharam um segundo braço sob `prefers-color-scheme`, sem o qual os `dark:` das telas de hoje não disparariam. Conjunto completo do shadcn (`--background`, `--foreground`, `--primary`, `--muted`, `--border`, `--ring`, `--destructive`, …) em `:root` e `.dark`, exposto por `@theme inline`. **`--background` e `--foreground` mantêm o nome**, porque `text-foreground/60` e `border-foreground/15` aparecem em toda tela existente — o que mantém a interface funcionando enquanto o Bloco B avança tela a tela. Manter `@media (prefers-color-scheme: dark)` para o estado `system`.

- [x] **Task 5 — Seletor de tema.** Feito em `5aabdd8`. `src/theme/{theme,server,actions,switcher}` espelhando `i18n/`, 6 testes novos, e os quatro estados conferidos ao vivo pelo markup do `<html>`. `src/theme/theme.ts` (cookie `NEXT_THEME`, resolução com fallback), `src/theme/switcher.tsx`, server action gravando e revalidando, classe no `<html>` do `layout.tsx`. Espelha `i18n/locale.ts` e `i18n/switcher.tsx` linha a linha. Teste em `src/theme/theme.test.ts`: cookie desconhecido cai em `system`, `system` não escreve classe. Chaves novas nos **dois** dicionários (o teste de paridade cobra).

- [x] **Task 6 — Componentes base.** Feito em `0f8ccb6`, 16 primitivas. O `sonner` trouxe `next-themes` junto e foi modificado para receber o tema por prop — a D5 recusou essa dependência, e ela é o segundo dono do fato em que o mecanismo inteiro se apoia. `npx shadcn@latest add button input textarea label select checkbox badge card table dialog alert-dialog collapsible separator tooltip skeleton sonner`. Nada de tela ainda: este commit só traz as primitivas e é conferido pelo `next build`.

---

## Bloco B — Redesenho das telas

Um commit por tela. Duas regras invioláveis: **nenhum literal de texto** (tudo por chave de dicionário, os dois idiomas), e **nenhuma mudança de comportamento** — o que muda é a forma.

- [x] **Task 7 — Casca e painel.** `65bdbe2`. Header fixo, `TooltipProvider` montado, e a coluna de falhas do painel virou a faixa segmentada — `runBands` em `lib/runs.ts`, com testes. `layout.tsx` (navegação com os dois seletores, idioma e tema), `app/page.tsx` (o painel do mês em `Table` e `Card`), `components/api-failure.tsx`.

- [x] **Task 8 — Ferramentas.** `ac6a885`. `ConfirmButton` nasceu aqui, e o `<details>` virou `Collapsible`. `tools/page.tsx`, `tool-form.tsx`, `tool-actions.tsx`.

- [x] **Task 9 — Agentes.** `951de36`. Lista, formulário, ações, detalhe, memória, retomada e disparo. `RunStatusBadge` e as tonalidades de desfecho saíram daqui. `agents/page.tsx`, `agent-form.tsx` (376 linhas, a maior), `agent-actions.tsx`, `agents/[id]/*`. O `<select>` de provedor/modelo vira `Select`; o estado arquivado vira `Badge` em vez de `opacity-60`.

- [x] **Task 10 — Gatilhos e bases.** `cb780cd`. `triggers/*`, `knowledge-bases/*`.

- [x] **Task 11 — Execuções, e o fim do `window.confirm`.** `20a3835`. Oito diálogos nativos em cinco arquivos, zero agora. **Desvio:** os erros de formulário **não** foram para `sonner` — um toast some, e recusa de formulário é a mensagem que precisa ficar. O `sonner` foi desinstalado em vez de ficar montado sem uso. `runs/[id]/page.tsx` e `timeline.tsx`. Toda confirmação — `timeline.tsx:88` e os quatro `*-actions.tsx` — passa a `AlertDialog`. Não é só estética: um diálogo nativo bloqueia a thread e não é estilizável nem traduzível pelo dicionário. Erros de formulário passam a `sonner`.

*Demonstrável ao fim do bloco:* as sete telas redesenhadas, nos dois idiomas e nos três estados de tema.

---

## Bloco C — Subagentes: dados e cadastro (F5.1)

- [x] **Task 12 — Migração `0006_subagents`.** `7e4da34`. Sobe/desce/sobe conferido, e as quatro regras exercidas contra o Postgres real. `agent_subagents` exatamente como a §4.3 a escreve: PK `(coordinator_id, subagent_id)`, `UNIQUE (coordinator_id, alias)`, `CHECK (coordinator_id <> subagent_id)`, `subagent_id` com `ON DELETE RESTRICT` e `coordinator_id` com `ON DELETE CASCADE`. `downgrade` derruba a tabela.

- [x] **Task 13 — Linha, domínio e leitura.** `d36f7cf`. O carregamento ansioso precisou ser explícito: a relação é auto-referencial pela tabela de vínculo, e o SQLAlchemy para no primeiro nível do ciclo. `AgentSubagentRow` em `db/models.py` e relação em `AgentRow` com `lazy="selectin"`, no padrão de `AgentToolRow`. `_agent_subagent_links` ao lado de `_agent_tool_links` (`repositories.py:305`), deduplicando com `dict.fromkeys` pelo mesmo motivo. `replace_links` ganha `subagents=None`, com a mesma distinção entre `None` e `[]` que o docstring de `repositories.py:475` já explica. `to_agent` preenche o campo novo.
  No domínio: `Subagent` com `alias`, `task_hint` e o `Agent` aninhado — o runtime precisa do agente inteiro para rodar o sub-grafo. Profundidade 1 significa que o aninhado tem `subagents` sempre vazio, e é isso que `build_graph` afirma (D4).

- [x] **Task 14 — Validações e rota.** `dbe835e`. Seis recusas nomeadas, profundidade checada nas duas direções. `MAX_SUBAGENTS`/`MAX_DELEGATION_DEPTH` em `domain/models.py`; prefixo `delegate_to_` reservado no validador de `Tool.name` (D3); `alias` com padrão `^[a-z0-9_]{1,32}$`.
  `api/schemas.py`: `AgentWrite` ganha `subagents`, `AgentOut` os publica. `routes/agents.py` reaproveita o helper de validação que a Task 5 da Fase 4 extraiu. Códigos novos em `api/errors.py`: `unknown_subagents`, `subagent_depth_exceeded`, `too_many_subagents`, `subagent_alias_taken`, `subagent_is_self`, `subagent_archived`, `subagent_in_use` — o último é o 409 do `DELETE` de um agente que é subagente de alguém, no padrão de `tool_in_use`.

- [x] **Task 15 — Cadastro na interface.** `3af12d4`. Achou de quebra um defeito da Fase 1: `search_knowledge_base` era cadastrável pela API, porque a rota nunca constrói um `Tool` do domínio. Seção de subagentes em `agent-form.tsx` (escolher agente, alias, `task_hint`), já em shadcn. A lógica — limite de 5, alias único, agente inelegível — vai para `lib/forms.ts`, com teste (D7). O campo de `task_hint` traz a orientação de redação que a §4.3 pede: ele faz pela delegação o que `description` faz por uma ferramenta.

---

## Bloco D — Delegação no runtime (F5.2)

> **Ordem executada:** a Task 19 foi feita antes da 17 e da 18. O teste ponta a ponta da delegação precisa da ferramenta ligada ao modelo, e ligá-la é a Task 19 — na ordem escrita, as duas tarefas do meio só teriam teste depois da última.

- [x] **Task 16 — `graph/delegate_tool.py`.** Ao lado de `knowledge_tool.py` e pelo mesmo motivo que aquele módulo dá para não estar dentro de `graph/tools.py`. Constrói um `StructuredTool` por subagente: nome `delegate_to_<alias>`, schema `{task: str}`, descrição a partir de `task_hint`. A corrotina compila e roda o grafo do subagente com estado novo — `{messages: [HumanMessage(task)], iteration: 0}` — e devolve **só** o texto final. O isolamento de contexto é a razão de ser da delegação (§3.5.4); sem ele o custo dobra sem ganho. Falha e estouro de iteração atravessam como texto (D8).

- [x] **Task 17 — Eventos aninhados.** `AgentEvent` ganha `parent_ref`, `id` e `model` (D1, D9). `LangGraphRuntime` aprende quais `tool_call_id` são delegações — mesmo mecanismo de `_search_calls` (`langgraph_runtime.py:119`) — e emite `DELEGATION` na chamada e `DELEGATION_RESULT` no retorno, com os payloads que a §4.6 fixa: `{alias, subagent_id, task}` e `{alias, output, steps, cost_cents}`. Os eventos do sub-grafo saem com `parent_ref` preenchido.

- [x] **Task 18 — Gravar o filho debaixo do pai.** `_step_insert` aceita `parent_step_id` (`repositories.py:607`); `add_step` devolve `(ordinal, id)` em `db_run_store.py:82` e no `RunStore` do executor; `RunExecutor` mantém o mapa `tool_use_id` → id e carimba `id`/`ordinal` antes de publicar. `accumulate_usage` passa a usar `event.model or agent.model`.

- [x] **Task 19 — `build_graph` monta as ferramentas de delegação.** Depois das registradas e da busca, pela mesma regra de ordem. Um coordenador sem subagente não ganha ferramenta nenhuma a mais — e a asserção de profundidade da D4 mora aqui.

*Demonstrável ao fim do bloco:* um coordenador delega, o custo consolida, e `run_steps` tem linhas com `parent_step_id` preenchido.

---

## Bloco E — Timeline aninhada (F5.3)

- [x] **Task 20 — A API publica a árvore.** `RunStepOut` (`api/schemas.py:817`) ganha `id` e `parent_step_id`; as frames SSE carregam os mesmos campos, porque o executor já os carimba (Task 18).

- [x] **Task 21 — `nestSteps` em `lib/runs.ts`.** Função pura: lista plana → nós com filhos, preservando a ordem por `ordinal` e tolerando um filho que chegue antes do pai pelo stream. Testada em `lib/runs.test.ts`, que é o que torna a D7 sustentável. `mergeStep` continua deduplicando por `ordinal`, sem mudança.

- [x] **Task 22 — Bloco recolhível.** `timeline.tsx` usa `Collapsible`: passos de subagente recolhidos por padrão, com cabeçalho mostrando alias, número de passos e custo — que é o que `delegation_result` carrega. Chaves novas nos dois dicionários.

---

## Bloco F — Semeadura e acabamento (F5.4)

- [x] **Task 23 — Coordenador na semeadura.** `enxame/seed.py` ganha um subagente e um coordenador que o aciona, idempotentes por nome como todo o resto do arquivo. O gatilho continua **desabilitado**, pelo motivo que o docstring do módulo já defende.

- [x] **Task 24 — README e verificação.** README com delegação e `docs/2026-08-15-fase-5-construcao.md` entraram na construção. `docs/2026-08-15-fase-5-verificacao.md` fechado em 29/08/2026: pilha subida (Docker Desktop, mais o profile `tracing` do Langfuse), roteiro de onze itens rodado ao vivo contra provedor real, `make check-all` verde (926+127+208 testes), `make seed` idempotente, migração `0006` sobe/desce/sobe. Único obstáculo foi de ambiente (Avast interceptando TLS dentro dos containers), contornado só para a sessão de verificação — ver o documento para o detalhe.

---

## Verificação

**Automática, a cada tarefa:** `make check` (unitários da API, `ruff`, testes do web, `tsc`, `eslint`, `next build`).
**Nas fronteiras de bloco:** `make check-all`, com a pilha de pé.
**Migração `0006`:** sobe, desce (a tabela some) e sobe de novo contra o Postgres do compose — o padrão desde a `0004`.

**Ao vivo, com a pilha de pé.** Desligar todo gatilho herdado **antes**.

1. Percorrer as sete telas nos três estados de tema e nos dois idiomas. Forçar um 409 (nome de ferramenta duplicado) em cada idioma e conferir que o `AlertDialog` e o toast traduziram.
2. Recarregar com o tema escuro escolhido e confirmar que **não há flash** de claro — a classe sai do servidor (D5).
3. Cadastrar uma ferramenta chamada `delegate_to_x` e conferir a recusa no cadastro (D3).
4. Montar um coordenador com dois subagentes. Tentar um sexto (recusa), tentar a si mesmo (recusa), tentar um agente que já é coordenador (recusa por profundidade), tentar dois aliases iguais (recusa).
5. Executar o coordenador contra um provedor real. Conferir na timeline: passo `delegation`, bloco recolhido com os passos do subagente, `delegation_result` com custo.
6. Conferir no banco que os passos do subagente têm `parent_step_id` preenchido, e que `runs.cost_cents` do coordenador é a soma — com o subagente **em outro modelo**, que é o caso que a D9 existe para não errar.
7. Apontar um subagente para uma ferramenta que falha e conferir que o coordenador continua e decide o curso (D8), em vez de a execução morrer.
8. Baixar o `max_iterations` do subagente a 1 e conferir que o coordenador recebe resultado parcial, não uma execução `exhausted`.
9. Excluir um agente que é subagente de alguém: 409 `subagent_in_use`. Arquivá-lo e conferir o que a delegação faz então.
10. `make seed` em base limpa, duas vezes, conferindo idempotência e que **nada disparou**.
11. Um trace de delegação no Langfuse, com o sub-grafo visível.
