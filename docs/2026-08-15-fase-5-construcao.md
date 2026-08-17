# enxame — Fase 5: registro de construção

**Data:** 15 a 17/08/2026.

> **Este documento não é uma verificação.** A Fase 5 foi construída e testada; **não foi
> executada ao vivo contra um provedor real em nenhum momento**, e nenhuma linha dela viu um
> Postgres. O que segue é o que entrou, os desvios, e — a parte que importa mais — o que
> continua sem observação. O documento de verificação da Fase 5 ainda precisa ser escrito,
> depois de o roteiro do fim ser rodado.

Plano executado: `superpowers/plans/2026-08-15-enxame-fase-5.md`. Entregas F5.1 a F5.4 da
§8.1, mais o ponto novo pedido nesta fase — usabilidade e redesenho com shadcn/ui — e o Bloco
0, que fechou a verificação pendente da Fase 4 antes de qualquer linha nova.

---

## O que entrou

| Bloco | Entrega | Onde |
| --- | --- | --- |
| 0 | `archived` no `Literal` de `Agent.status`; roteiro da Fase 4 rodado | `domain/models.py`, `docs/2026-08-15-fase-4-verificacao.md` |
| A | shadcn/ui, tokens, tema em cookie com três estados | `components.json`, `app/globals.css`, `src/theme/` |
| B | As sete telas redesenhadas, nos dois idiomas | 32 arquivos sob `src/`, incluindo `components/{confirm-button,run-strip,run-status}.tsx` |
| C | Tabela `agent_subagents`; domínio, leitura, validação, rota e formulário | migração `0006`, `domain/models.py`, `db/repositories.py`, `api/routes/agents.py`, `agents/agent-form.tsx` |
| D | `delegate_to_<alias>` como ferramenta; eventos aninhados; custo consolidado | `graph/delegate_tool.py`, `adapters/langgraph_runtime.py`, `services/run_executor.py` |
| E | `id` e `parent_step_id` na API; `nestSteps`; bloco recolhível | `api/schemas.py`, `lib/runs.ts`, `runs/[id]/timeline.tsx` |
| F | Coordenador e subagente na semeadura; README | `enxame/seed.py`, `README.md` |

**Suítes:** 926 testes unitários da API (861 ao fim da Fase 4), 208 no frontend (176).
`ruff check`, `ruff format --check`, `tsc --noEmit`, `eslint` e `next build` limpos.

---

## Decisões que a execução fechou

| # | Decisão | Onde está escrita |
| --- | --- | --- |
| D1 | O runtime emite `parent_ref` (id da chamada); o executor o resolve em `parent_step_id` | `domain/events.py`, `services/run_executor.py` |
| D2 | Delegação é ferramenta, não nó — desvio deliberado da §3.5.2 | `graph/delegate_tool.py` (docstring do módulo) |
| D3 | `delegate_to_` é prefixo reservado, recusado no cadastro | `domain/models.py`, `api/schemas.py` |
| D4 | Profundidade 1 validada na rota **e** afirmada no `build_graph` | `api/routes/agents.py`, `graph/builder.py` |
| D5 | Tema em cookie, `.dark` por classe, `system` sem classe | `src/theme/theme.ts` |
| D6 | `components.json` aponta para `src/`, não para a raiz | `apps/web/components.json` |
| D7 | O redesenho não trouxe jsdom; o que precisa de teste foi para `lib/` | `vitest.config.mts` |
| D8 | Subagente que falha devolve texto; que estoura devolve resultado parcial | `graph/delegate_tool.py` |
| D9 | `AgentEvent.model` diz a que preço aqueles tokens foram comprados | `services/run_executor.py` |

### Três desvios deliberados, além da D2

**Confirmações convertidas tela a tela, não numa varredura final.** O plano punha o fim do
`window.confirm` na Task 11. Cada tela redesenhada já tocava nos mesmos botões, e adiar a
troca significaria abrir os cinco arquivos duas vezes.

**Erros de formulário continuaram inline, e o `sonner` foi desinstalado.** O plano previa
toast. Um erro de validação pertence ao campo que o causou, e um toast que some sozinho é a
única mensagem da tela que o operador pode perder por não estar olhando. Deixar a dependência
montada e não usada seria pior que remover.

**A Task 19 foi executada antes da 17 e da 18.** O teste ponta a ponta da delegação precisa da
ferramenta ligada ao modelo, e ligá-la *é* a Task 19; na ordem escrita, as duas tarefas do meio
só teriam teste depois da última.

### Um desvio pequeno da §4.6, que vale registrar

O payload de `delegation_result` carrega `tool_use_id` além de `{alias, output, steps,
cost_cents}`, e o de `delegation` também. É o que pareia um resultado com a delegação que ele
responde: parear por alias quebra exatamente quando um coordenador delega duas vezes ao mesmo
alias na mesma resposta, que é quando o operador mais precisa distinguir os dois. A timeline lê
o custo desse passo para rotular o bloco do outro.

---

## Quatro defeitos que a verificação da Fase 4 expôs

Estão no `docs/2026-08-15-fase-4-verificacao.md` com detalhe; ficam aqui porque três deles são
código que a Fase 5 dependeu de estar certo.

1. **`PATCH` inexistente no proxy Next.** `route.ts` exportava `GET`, `POST` e `DELETE`; o
   Next responde 405 automático a um verbo não declarado, então **toda** edição pela interface
   falhava. Arquivar um agente era impossível.
2. **`Agent.status` sem `archived`.** `to_agent` levantava `ValidationError` para uma linha
   arquivada, e o ramo de `run_executor.py` que `refusal_for` existe para servir era
   inalcançável pelo worker.
3. **Cancelar uma execução em curso gravava `failed`.** O `finally` do executor escrevia o
   estado terminal padrão incondicionalmente, sobrescrevendo o `cancelled` que a rota tinha
   acabado de gravar. O reparo é um `UPDATE` condicional, no padrão de `_claim_update`.
4. **`search_knowledge_base` era cadastrável pela API.** O validador do domínio nunca esteve no
   caminho da rota. Confirmado criando a ferramenta de verdade (201). O reparo é o mesmo que a
   D3 desta fase usa para o prefixo `delegate_to_`.

---

## O que **não** foi verificado

Esta é a parte do documento que serve para alguma coisa.

**Nada da Fase 5 rodou contra um Postgres.** A migração `0006_subagents` nunca subiu, nunca
desceu e nunca subiu de novo. As três restrições que ela declara — `UNIQUE (coordinator_id,
alias)`, `CHECK (coordinator_id <> subagent_id)` e os dois `ON DELETE` assimétricos — são
argumentos escritos, não comportamento observado. O 409 `subagent_in_use` depende do
`RESTRICT`; se o `RESTRICT` não estiver lá, a exclusão passa e leva o vínculo junto.

**Nenhuma delegação foi executada.** O caminho inteiro do Bloco D é exercido por um modelo
roteirizado. O que um provedor real faz com uma ferramenta chamada `delegate_to_runbooks` — se
a chama, com que texto, se respeita o "não pode ver esta conversa" da descrição — é a única
pergunta que os testes não podem responder, e é a pergunta da fase.

**Nenhum passo foi gravado com `parent_step_id` preenchido.** O executor resolve o mapa e a
coluna existe desde a Fase 1, mas as duas pontas nunca se encontraram numa transação.

**O custo consolidado (D9) nunca foi somado de verdade.** O teste fixa `0.0203` contra
`0.0335` num modelo diferente, o que prova a aritmética; não prova que `runs.cost_cents` do
coordenador termina sendo a soma.

**As suítes de integração não rodaram nesta fase.** São 114+ testes que precisam da pilha de
pé, e o Docker não subiu na máquina onde a fase foi construída.

**Dois itens do roteiro da Fase 4 seguem pendentes** (item 4, as telas nos dois idiomas, e o
item 13, reconexão do `EventSource`), agora com o agravante de que as telas foram reescritas
por inteiro no Bloco B depois que aquele roteiro foi escrito.

**O `make seed` novo nunca rodou.** A idempotência do par coordenador/subagente é a mesma de
todo o arquivo, mas `coordinator.subagents = [AgentSubagentRow(...)]` é a primeira atribuição
de relação desse tipo no projeto.

---

## Roteiro de verificação, para quando a pilha subir

Está no plano, na seção *Verificação*, com onze itens. Os que mais importam, na ordem em que
falham mais barato:

1. `0006` sobe, desce (a tabela some) e sobe de novo.
2. `make check-all` com a pilha de pé.
3. `make seed` em base limpa, duas vezes, conferindo que nada disparou.
4. Cadastrar `delegate_to_x` como ferramenta e conferir a recusa (D3).
5. Montar um coordenador: um sexto subagente, ele mesmo, um agente que já coordena, dois
   aliases iguais — quatro recusas.
6. Executar contra um provedor real, com o subagente **em outro modelo**, e conferir no banco
   que `runs.cost_cents` do coordenador é a soma (D9).
7. Apontar o subagente para uma ferramenta que falha (D8) e baixar seu `max_iterations` a 1.
8. Excluir um agente que é subagente de alguém: 409 `subagent_in_use`.
9. As sete telas nos três estados de tema e nos dois idiomas — o que fecha o item 4 da Fase 4.
