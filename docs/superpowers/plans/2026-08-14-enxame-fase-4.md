# enxame — Fase 4: Governança, acabamento, i18n e CRUD completo — Plano de Implementação

> **Para trabalhadores agênticos:** SUB-SKILL OBRIGATÓRIA: use superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans para implementar este plano tarefa a tarefa. Os passos usam sintaxe de checkbox (`- [ ]`) para rastreamento.

**Referência:** `docs/superpowers/specs/2026-08-09-enxame-design.md` (v2.1), §5.5, §6.1, §8.1.
Entregas **F4.2, F4.4, F4.5 e F4.6** — F4.1 e F4.3 saíram antecipadas na Fase 3.

## Contexto

A Fase 3 fechou conhecimento, memória e `transform`. O que sobrou é de duas naturezas
diferentes, e as duas viraram urgentes ao mesmo tempo:

1. **Governança (§8.1, F4.2 a F4.6).** `runs.cost_cents` já é escrito desde a Fase 3, mas
   nada o consome. O `MAX_CHAIN_DEPTH=5` continua sendo a **única** barreira contra um
   encadeamento cíclico — a spec (§5.5) trata o teto mensal como a barreira final, e ele
   nunca foi construído. As três verificações ao vivo terminaram com a mesma observação:
   o gasto é proporcional ao tempo, e ninguém está olhando.
2. **Usabilidade (pontos novos, pedidos nesta conversa).** A plataforma não fala português,
   e metade das entidades não pode ser editada nem excluída: um agente só muda de `status`,
   uma ferramenta só liga e desliga, uma base não muda nem de nome. Errar o objetivo de um
   agente hoje significa recriá-lo e perder o histórico que liga as execuções a ele.

**A interface não muda de forma.** Nada aqui é redesenho: as telas continuam exatamente como
estão, com os mesmos componentes e a mesma estética mínima. O que entra é texto vindo de
dicionário em vez de literal, e botões de editar/excluir no padrão que `tool-actions.tsx` e
`base-actions.tsx` já estabeleceram.

## Escopo

**Dentro:** F4.2, F4.4, F4.5, F4.6; internacionalização en-US/pt-BR; CRUD completo em todas
as entidades; os cinco itens de urgência de `docs/2026-08-14-fase-3-verificacao.md`; e
`POST /runs/{id}/cancel`, que a §6.1 promete e nenhuma fase reclamou.

**Fora, com motivo:**

| Item | Por quê |
| --- | --- |
| Itens 10 e 11 do doc de melhorias (autenticação, segredos cifrados) | O próprio doc os condiciona ao dia em que a instância deixar de ser local. Esse dia não é este |
| Item 4 (jsdom + React Testing Library) | A disciplina atual — extrair lógica para `lib/` e testar lá — cobre o i18n bem: o teste que importa é o de paridade de chaves, e ele roda em `lib/`. Adicionar jsdom é uma decisão de infraestrutura de teste que merece a sua própria conversa |
| Item 5 (retomada real do `EventSource`) | Não é código a escrever, é uma observação a fazer. Entra no roteiro de verificação, não como tarefa |
| Item 7, metade "versionar" | Editar entra; versionar não. Ver D3 |
| Fase 5 (subagentes) | Fase seguinte |

**Uma correção ao doc de verificação da Fase 3.** Ele registra que "`gemini-3.5-pro` está no
catálogo que o `/providers` publica". **Não está, e nunca esteve** — `git log -S` não encontra
uma linha sequer, e `GOOGLE_MODELS` em `adapters/chat_models.py:106` não tem nenhum modelo
`pro`. O defeito real é outro e continua de pé: **nada confere o catálogo contra o que a chave
alcança**. Um modelo listado que a chave não serve 404 na primeira execução, e a lista é
mantida à mão. É isso que a Task 20 ataca — não a remoção de uma entrada que não existe.

---

## Decisões a fechar antes de implementar

### D1 — Onde o teto mensal é avaliado

Avaliar a cada evento significa um `SUM` sobre `runs` por passo de toda execução. Avaliar no
fim de cada execução custa uma consulta por execução e deixa **uma** execução passar do teto.

**Recomendação:** no fim da execução, em `tasks/runs.py`, ao lado do encadeamento e da
memória. E escrever no módulo, sem eufemismo, que a granularidade é uma execução: um teto que
estoura por uma execução é um teto; um teto imaginado como exato é uma mentira que alguém vai
descobrir com a fatura.

### D2 — O que `resume` faz com o mês corrente

Se `POST /agents/{id}/resume` só limpa o `status`, a próxima execução termina, o serviço soma
o mês de novo, encontra o mesmo estouro e repausa o agente. O botão vira decorativo.

**Recomendação:** `resume` grava `cap_override_month` com o mês corrente, e o serviço não
repausa enquanto essa marca valer. É explícito, expira sozinho na virada do mês, e faz a
retomada ser um ato registrado — que é o que a §5.5 pede ao recusar retomada automática.

### D3 — Editar sem versionar

A §6.1 prevê `PATCH /agents/{id}` completo; o item 7 do doc de melhorias argumenta que editar
sem versionar faz uma execução de ontem ser lida sob a configuração de hoje.

**Recomendação:** editar agora, versionar depois, e **dizer isso no docstring do `PATCH` e na
tela**. Versionamento é tabela nova, chave estrangeira nova em `runs` e uma pergunta de
produto ("o que a timeline mostra quando a versão mudou?") que não cabe junto de outras 24
tarefas. O que reduz o dano hoje é o `updated_at` já existente e a frase certa na tela.

### D4 — Excluir agente

`runs.agent_id` é `ON DELETE CASCADE`: excluir um agente hoje levaria junto toda a sua
história de execução e de custo — justamente do agente que alguém quer excluir por ter
gastado demais.

**Decidido (nesta conversa):** `DELETE` passa apenas quando o agente não tem execução
nenhuma. Com histórico, responde 409 nomeando a alternativa, e a alternativa é um terceiro
`status`: `archived` — some das listas, recusa execução, preserva a timeline e o custo. Cada
gate de recusa no código já está escrito como `!= "active"` **exatamente** para este dia
(`run_executor.py:146`, `routes/agents.py:266`); a Fase 4 é a cobrança dessa aposta.

### D5 — Erro da API com código

**Decidido (nesta conversa):** a API passa a publicar um `code` estável junto do `detail` em
inglês; o web traduz o `code` e cai no `detail` cru quando não o conhece.

Implementar como *handler* de exceção, não trocando o tipo de `detail`: `detail` continua
string e o corpo ganha um campo irmão.

```python
# api/errors.py
class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None: ...
# → {"detail": "a tool with that name already exists", "code": "tool_name_taken"}
```

Qualquer cliente que já lia `detail` continua funcionando; o web ganha o que traduzir. Os 422
do Pydantic ficam como estão — são erros de campo, e o formulário já os mostra.

### D6 — Idioma: cookie, sem mexer nas rotas

**Decidido (nesta conversa):** `NEXT_LOCALE` em cookie, `Accept-Language` como palpite
inicial, seletor no header. Nenhum arquivo de página se move, nenhuma rota muda.

O custo a assumir por escrito: sem segmento na URL, **nenhuma página pode ser estática por
locale**. Todas já são `force-dynamic`, então o custo é zero hoje — e é a frase a reler no dia
em que alguém quiser cache.

---

## Bloco A — Fundação: erros com código e i18n

Primeiro, porque tudo depois dele escreve tela. Feito por último, cada tela dos Blocos B a E
teria de ser reaberta para trocar literal por chave.

- [ ] **Task 1 — `code` em toda recusa da API.**
  `apps/api/src/enxame/api/errors.py` novo (`ApiError` + handler registrado em
  `api/main.py`); migrar os `HTTPException` de `routes/agents.py`, `tools.py`, `triggers.py`,
  `knowledge.py`, `runs.py`, `hooks.py`. Vocabulário inicial: `agent_not_found`,
  `agent_not_active`, `agent_name_taken`, `tool_not_found`, `tool_name_taken`, `tool_in_use`,
  `unknown_tool_ids`, `unknown_knowledge_bases`, `mixed_embedding_models`, `cursor_invalid`,
  `run_not_queued`, `base_not_found`, `document_too_large`, `documents_per_base_exceeded`.
  Testes: os de `tests/unit/test_api_*_routes.py` passam a afirmar o `code`, não a frase.

- [ ] **Task 2 — Dicionários e resolução de locale.**
  `apps/web/src/i18n/{en-US.json,pt-BR.json,dictionaries.ts,locale.ts}`. `getDictionary()`
  para server components (lê o cookie via `next/headers`), `I18nProvider` + `useT()` para os
  client components, alimentado uma vez no `layout.tsx`. `<html lang>` passa a vir do locale
  resolvido. Testes em `src/i18n/dictionaries.test.ts`: **os dois dicionários têm exatamente
  o mesmo conjunto de chaves** (o teste que impede tradução esquecida), chave ausente cai no
  próprio identificador, cookie desconhecido cai no padrão.

- [ ] **Task 3 — Seletor e formatação.**
  Seletor de idioma no `layout.tsx` (server action gravando o cookie + `revalidatePath`),
  visualmente no padrão dos links de navegação já existentes. `src/i18n/format.ts` com
  `formatDateTime` e `formatCost` sobre `Intl`, com `timeZone` explícito — hoje há
  `toLocaleString` renderizado nos dois lados, que é divergência de hidratação esperando
  acontecer. Testes de formatação por locale em `src/i18n/format.test.ts`.

- [ ] **Task 4 — Extração das telas existentes.**
  Um commit por tela: `layout` + home, `tools`, `agents`, `triggers`, `knowledge-bases`,
  `runs`. Nenhuma mudança de marcação além de trocar o literal pela chave. Junto: 
  `src/i18n/errors.ts`, mapa `code` → chave, com fallback para o `detail` cru; consumido por
  `describeFailure` em `lib/forms.ts` e pelo `ApiFailure`.

*Demonstrável ao fim do bloco:* a interface de hoje, inteira, em pt-BR e en-US.

---

## Bloco B — CRUD completo

- [ ] **Task 5 — `AgentPatch` completo.**
  Extrair `AgentWrite` como base comum de `AgentCreate` e `AgentPatch` em
  `api/schemas.py`, e extrair de `routes/agents.py:create_agent` o trecho que valida
  `tool_ids`/`knowledge_base_ids`/`one_embedding` para reuso nos dois handlers. Campos
  editáveis: `name`, `objective`, `guidance`, `provider`, `model`, `provider_params`,
  `max_iterations`, `tool_ids`, `knowledge_base_ids` — mais os já existentes. Docstring
  registra D3.

- [ ] **Task 6 — `archived` e `DELETE /agents/{id}`.**
  Migração `0005` (junto das colunas da Task 10). `status` ganha `archived`;
  `GET /agents` passa a aceitar `include_archived` (padrão falso). `DELETE` responde 204 sem
  execuções e 409 `agent_has_runs` com histórico, nomeando o arquivamento. Conferir as
  mensagens de recusa em `services/trigger_firing.py` e `services/run_executor.py`: os gates
  já são `!= "active"`, o que falta é a razão registrada dizer `agent_archived` em vez de
  `agent_paused`.

- [ ] **Task 7 — `ToolPatch` completo.**
  `name`, `description`, `input_schema`, `config` editáveis; `kind` não. Reaproveitar os
  validadores de `ToolCreate` por base comum, incluindo `resolve_input_schema` — editar um
  `transform` tem de regravar o schema gerado, e editar a `expression` tem de recompilá-la no
  cadastro, como a Fase 3 estabeleceu.

- [ ] **Task 8 — `PATCH /knowledge-bases/{id}`.**
  Só `name` e `description`. Campos de embedding recusados com
  `embedding_model_immutable` nomeando apagar-e-recriar: a D4 da Fase 3 continua valendo, e
  agora a recusa explica em vez de a rota simplesmente não existir.

- [ ] **Task 9 — Editar e excluir pela interface.**
  `agent-form.tsx`, `tool-form.tsx`, `base-form.tsx` e `trigger-form.tsx` ganham modo de
  edição por prop `initial` (o mesmo componente, `POST` ou `PATCH` conforme a prop).
  `agents/agent-actions.tsx` novo, no padrão de `tools/tool-actions.tsx`: editar, arquivar,
  excluir, com a confirmação que `base-actions.tsx` já usa. Lógica de formulário nova vai
  para `lib/forms.ts`, onde há teste.

---

## Bloco C — Governança de custo (F4.2)

- [ ] **Task 10 — Migração `0005`.**
  `agents.monthly_cap_cents NUMERIC(12,4) NULL` (nulo = sem teto), `agents.cap_warned_month
  TEXT NULL`, `agents.cap_override_month TEXT NULL`, `runs.celery_task_id TEXT NULL`
  (Task 15), e o `archived` da Task 6. Subir e descer contra o Postgres do compose.

- [ ] **Task 11 — `domain/governance.py`.**
  Função pura `evaluate_cap(spent, cap, warned_month, override_month, month) -> CapVerdict`
  (`OK` / `WARN` / `PAUSE`). Sem banco, sem I/O. Testes de limiar: 79,9%, 80%, 99,9%, 100%,
  já avisado no mês, override no mês, teto nulo.

- [ ] **Task 12 — Agregado por agente e mês.**
  `AgentRepository.month_to_date_cents(agent_id, month)` em `db/repositories.py`, `SUM` sobre
  `runs.cost_cents` no mês UTC corrente. Teste de integração com execuções em dois meses.

- [ ] **Task 13 — Aplicação no fim da execução.**
  `services/cost_ceiling.py`, chamado de `tasks/runs.py` ao lado do encadeamento e da
  memória — e **depois** deles, pela mesma razão que a D6 da Fase 3 deu ao encadeamento: o
  que já foi decidido não deve depender do que veio por último. `WARN` grava log
  `agent.cost_warned` e marca o mês; `PAUSE` grava `status='paused'`,
  `paused_reason='monthly_cost_cap'`. Escrever a granularidade da D1 no módulo.

- [ ] **Task 14 — `POST /agents/{id}/resume`.**
  Limpa `status` e `paused_reason`; quando a razão era o teto, grava `cap_override_month`
  (D2). Idempotente: um agente ativo responde 200 sem escrever nada.

- [ ] **Task 15 — `POST /runs/{id}/cancel`.**
  `pending` → `cancelled` pela mesma transição condicional que `claim` usa, de forma que um
  worker não possa reivindicar depois. `running` → `revoke(terminate=True)` sobre o
  `celery_task_id` gravado na criação. **Primeira coisa a cortar** se o bloco crescer: é a
  única tarefa da fase que a spec pede sem que nada dependa dela.

- [ ] **Task 16 — Teto e retomada na tela.**
  Campo de teto no formulário do agente; na tela do agente, gasto do mês contra o teto,
  `paused_reason` visível e botão de retomar; botão de cancelar numa execução em curso.

*Linha de corte natural:* aqui. Com os Blocos A a C, a fase já é demonstrável e o gasto tem
um limite que não depende de alguém olhar.

---

## Bloco D — As dívidas que a Fase 3 registrou

- [ ] **Task 17 — Memória na tela do agente** (urgência 2).
  `AgentOut` já publica `memory_summary`, `memory_summary_runs` e `memory_updated_at`, e o
  `PATCH` já reinicializa. Falta mostrar: o sumário é conteúdo de prompt que o operador nunca
  escreveu, e não vê-lo é o que torna inexplicável um agente que aprendeu algo errado.
  Inclui o interruptor `memory_enabled` e o botão de reinicializar.

- [ ] **Task 18 — Modelo de embedding por base** (urgência 3).
  `GET /embedding-providers` novo, espelhando `routes/providers.py` sobre
  `EMBEDDING_PROVIDERS` (`adapters/embedders.py:109` — já tem três modelos locais e um da
  OpenAI, com as dimensões). `base-form.tsx` ganha o select, com o aviso de que a escolha é
  permanente (a D4 da Fase 3, agora visível onde a decisão é tomada).

- [ ] **Task 19 — Documento preso em `processing`** (urgência 4).
  `sweep_stuck_documents` na task `tick`, espelhando `sweep_orphan_runs`
  (`services/trigger_scheduler.py:233`), marcando `failed` com `worker_lost` acima do
  `INGESTION_SOFT_TIME_LIMIT`. Mais `POST /knowledge-bases/{id}/documents/{id}/reingest`,
  porque hoje a recuperação é reenviar o arquivo e nada na tela diz isso.

- [ ] **Task 20 — Catálogo conferido contra a chave** (urgência 1).
  `POST /providers/{name}/models/{model}/probe`: uma chamada mínima ao provedor, reportando
  alcançável ou não, com o 404 traduzido para uma frase que nomeia a chave. Botão "testar" ao
  lado do select no formulário do agente. Sob demanda, não em toda listagem — uma verificação
  automática de doze modelos a cada carga de formulário é lenta e é gasto. Comentar no módulo
  que um catálogo estático não sabe o que uma chave alcança, e que esta rota é o reconhecimento
  disso.

---

## Bloco E — Acabamento (F4.4 a F4.6)

- [ ] **Task 21 — Agregados.** `GET /stats/overview?from&to`: por agente, execuções por
  status, tokens, custo, e gasto do mês contra o teto. Agregação em `db/repositories.py` com
  teste de integração.

- [ ] **Task 22 — Painel** (F4.4). A home deixa de ser dois cartões e passa a ser o painel —
  tabela simples, no mesmo estilo das listas atuais, traduzida por construção.

- [ ] **Task 23 — `make seed`** (F4.6). `apps/api/seeds/`, alvo no `Makefile`: uma ferramenta,
  um agente, uma base com um documento e um gatilho **desabilitado**. Idempotente. O gatilho
  nasce desligado de propósito: as Fases 2 e 3 gastaram cota do dia com agendamento ligado
  por acidente, e uma semeadura que dispara sozinha repete isso na primeira máquina nova.

- [ ] **Task 24 — Langfuse** (F4.5). Serviço no `docker-compose.yml`, chaves opcionais em
  `config.py` e `.env.example`, callback handler em `adapters/langgraph_runtime.py` inerte
  quando não há chave — pela mesma regra que rege OpenAI e Anthropic hoje.

- [ ] **Task 25 — README e verificação** (F4.6). README de operação; `.env.example`
  atualizado com teto, Langfuse e locale; e `docs/2026-08-14-fase-4-verificacao.md` com o
  registro da execução ao vivo.

---

## Verificação

**Automática, a cada tarefa:** `make check` (unitários da API, `ruff`, testes do web, `tsc`,
`eslint`, `next build`). **Nas fronteiras de bloco:** `make check-all`, com a pilha de pé.

**Migração `0005`:** subir, descer e subir de novo contra o Postgres do compose, conferindo
que as colunas somem e voltam — a `0004` foi verificada assim na Fase 3 e é o padrão.

**Ao vivo, com a pilha de pé** (desligar todo gatilho herdado **antes**, como a Fase 3 fez):

1. Trocar o idioma no header e percorrer as seis telas em pt-BR e en-US; forçar um 409
   (nome de ferramenta duplicado) em cada idioma e conferir que o texto traduziu.
2. Editar um agente (objetivo, modelo, ferramentas), executar, e conferir que a execução usou
   a configuração nova.
3. Excluir um agente sem execuções (204); tentar excluir um com histórico (409); arquivá-lo e
   conferir que ele some da lista, recusa execução manual e mantém a timeline.
4. Editar uma ferramenta `transform` com expressão inválida e conferir a recusa no cadastro.
5. Definir um teto de 0,05 ¢ num agente, executar duas vezes: aviso na primeira, pausa
   automática na segunda com `monthly_cost_cap`; retomar e conferir que a execução seguinte
   **não** repausa (D2).
6. Matar o worker no meio de uma ingestão, esperar o `tick`, conferir `failed`/`worker_lost` e
   reprocessar pelo botão.
7. Testar um modelo inexistente pelo botão de sondagem e conferir a frase.
8. `make seed` em base limpa, duas vezes seguidas, conferindo idempotência e que nada disparou.
9. Painel conferindo o custo por agente contra a soma das execuções na lista.
10. Um trace no Langfuse.
11. **Observação sem tarefa** (item 5 do doc de melhorias): com a timeline aberta, derrubar a
    rede por alguns segundos e ver se o browser reconecta enviando `Last-Event-ID`. É a única
    parte da Fase 1 cujo mecanismo central segue não observado; registrar o que acontecer.
