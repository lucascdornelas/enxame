# enxame — Plano de execução da Fase 3

## Contexto

O plano de conteúdo da Fase 3 existe e está aprovado
(`docs/superpowers/plans/2026-08-13-enxame-fase-3-conhecimento.md`, 14 tarefas em quatro
blocos). Este documento é o **outro** plano: como essas 14 tarefas viram commits, em que
ordem, contra qual portão, e onde você entra para revisar.

Ele existe porque a Fase 3 é grande demais para uma sessão só. As Fases 1 e 2 foram
executadas em sessões longas e cada uma terminou com defeitos que só a verificação ao vivo
achou — o que funcionou. O que não escala é a ausência de um ponto de retomada: sem estado
externo, uma sessão que acaba no meio da Task 9 recomeça lendo 40 commits para descobrir
onde estava.

**Decisões já tomadas:** `feat/fase-3` empilha sobre `feat/fase-2`; execução sequencial com
revisão por tarefa (`superpowers:executing-plans`); `make check` entra como Task 0; o
provedor da verificação ao vivo fica para a Task 14.

---

## O estado do repositório, e o que a escolha de empilhar custa

| Fato | Consequência |
| --- | --- |
| `main` tem 3 commits; Fases 1 e 2 (~40 commits) vivem em `feat/fase-2` | `git log main..feat/fase-3` vai listar as três fases juntas |
| `feat/fase-1` está **inteiramente contida** em `feat/fase-2` | Branch morta; não confundir com um ponto de retomada |
| Não há remote e não há CI | Nenhum portão roda sozinho. Tudo o que não for rodado à mão, não foi rodado |

**A unidade de revisão desta fase não é `main`, é `feat/fase-2`.** Depois de empilhar, o
diff que interessa é:

```
git diff feat/fase-2...feat/fase-3
git log --oneline feat/fase-2..feat/fase-3
```

Registrar isso agora, porque daqui a três semanas `git log main..` parece o comando certo e
devolve o histórico inteiro do projeto.

**Dívida assumida, não resolvida:** `main` continua significando "o commit inicial" em vez
de "o que está pronto e verificado". A escolha foi adiar; a hora natural de pagar é ao fim
da Fase 3, mergeando as três fases de uma vez.

---

## Task 0: Preparar o terreno

Antes de qualquer código.

- [x] **Passo 1: Branch e o plano commitado**

```
git checkout -b feat/fase-3            # a partir de ebec8e5, topo de feat/fase-2
git add docs/superpowers/plans/2026-08-13-enxame-fase-3-conhecimento.md
```

Commit: `docs: plan knowledge, memory and transform for phase 3`

O plano entra **antes** da primeira tarefa, e não junto dela: é o documento que as 14
tarefas seguintes editam ao marcar seus checkboxes, e um plano que chega no meio não tem
como registrar o começo.

- [x] **Passo 2: `make check`**

Hoje um checkpoint são seis comandos em dois diretórios, e um checkpoint caro é um
checkpoint que não acontece. Dois alvos novos no `Makefile`, ao lado dos que já existem:

```makefile
check:      # tudo que roda sem servidor: pytest, ruff, vitest, tsc, eslint, next build
check-all:  # check + test-integration (exige o compose de pé)
```

`check` precisa continuar sendo executável numa máquina sem Postgres — é a mesma disciplina
que fez `addopts` desselecionar os testes de integração por padrão, e pela mesma razão: uma
suíte vermelha por ausência de infraestrutura é uma suíte cujo vermelho ninguém lê.

Commit: `chore: add a single gate for the full check suite`

> **`make` não está instalado na máquina de desenvolvimento.** Descoberto ao rodar o portão
> pela primeira vez, e vale para **todos** os alvos — `make test` e `make lint` já eram
> igualmente inalcançáveis aqui antes desta fase. Os alvos ficam porque são a convenção do
> repositório e funcionam em qualquer ambiente com `make`; nesta máquina o portão se roda
> pelos comandos que os alvos encapsulam:
>
> ```
> cd apps/api && uv run pytest -q
> cd apps/api && uv run ruff check . && uv run ruff format --check .
> cd apps/web && npm test && npx tsc --noEmit && npm run lint && npm run build
> ```
>
> Linha de base verificada em `6ffb3f3`: 562 unitários, 109 no web, ruff e tsc limpos,
> `next build` completo.

---

## O laço, igual em todas as 14 tarefas

Cada tarefa é **um commit** e **um ponto de revisão**. O laço não varia:

1. Ler a tarefa em `2026-08-13-enxame-fase-3-conhecimento.md`
2. **Testes primeiro** (`superpowers:test-driven-development` — skill rígida, não adaptar)
3. Implementar até os testes passarem
4. Rodar o portão da tarefa (tabela abaixo)
5. Marcar os checkboxes da tarefa **no plano de conteúdo**
6. Commit com o assunto que a tabela nomeia
7. Reportar e parar

**O passo 5 é o que torna a fase retomável.** Os checkboxes no arquivo commitado são o
estado; uma sessão nova lê o plano e sabe onde parou sem reconstruir nada. É por isso que o
plano de conteúdo usa `- [ ]` e não prosa.

**O relatório de cada ponto de revisão lidera pela decisão, não pelo diff.** Com 14 portões
o risco real é o carimbo automático, e um resumo de arquivos tocados é exatamente o que se
carimba sem ler. O que vai no topo: qual decisão a tarefa fechou, o que ela recusou fazer, e
o que descobriu que o plano não previa.

---

## As 14 tarefas: portão e commit

`U` = `make test` · `I` = `make test-integration` · `L` = `make lint` · `W` = portão do web
(vitest, tsc, eslint, next build) · `M` = `alembic upgrade head` **e** `downgrade -1` contra
o Postgres do compose

| # | Tarefa | Portão | Commit |
| --- | --- | --- | --- |
| 1 | `run_id` até o executor | U L | `refactor: thread the run id down to the tool executors` |
| 2 | `TransformExecutor` | U I L M? | `feat: add the transform tool kind` |
| 3 | Formulário por `kind` | W | `feat: make the tool form sensitive to the tool kind` |
| 4 | Catálogo de modelos e `cheap_model` | U L W | `feat: publish a model catalogue for each provider` |
| 5 | Preços e `cost_cents` | U I L W | `feat: price a run from the tokens it reported` |
| 6 | Paginação com cursor | U I L W | `feat: paginate runs with a cursor` |
| 7 | Schema de conhecimento | U I L **M** | `feat: add the knowledge tables and the chunk indexes` |
| 8 | Protocolo `Embedder` | U L | `feat: add the embedder protocol with fastembed and openai` |
| 9 | Ingestão | U I L | `feat: ingest a document into chunks and embeddings` |
| 10 | Busca e passo `retrieval` | U I L | `feat: search the knowledge base as an agent tool` |
| 11 | Rotas de conhecimento | U I L | `feat: manage knowledge bases and documents over http` |
| 12a | Proxy binário no web | W | `fix: forward binary bodies through the api proxy` |
| 12b | Tela de bases | W | `feat: add the knowledge base screen with ingestion status` |
| 13 | Memória | U I L **M** | `feat: summarise an agent's memory after a successful run` |
| 14 | Verificação ao vivo | `make check-all` | `docs: record the phase 3 run and what it exposed` |

**Task 2 não deveria precisar de migração** — `transform` só lê `run_steps`, que já existe.
Se durante a implementação aparecer necessidade de coluna, é sinal de que o desenho do
`StepReader` saiu do trilho; parar e revisar antes de escrever a migração.

**Task 7 carrega `agent_knowledge_bases`**, que a Task 10 vai usar. Tabela é schema, e
schema é da tarefa de schema — deixá-la para a Task 10 significaria duas migrações onde uma
basta.

**Task 12 são dois commits e uma tarefa.** O conserto do proxy é `fix` e a tela é `feat`;
juntá-los num commit esconde a correção de um defeito real dentro de uma funcionalidade
nova, e é a correção que alguém vai procurar depois.

---

## Fronteiras de sessão

Os quatro blocos do plano de conteúdo são as fronteiras naturais, e ao cruzar cada uma o
contexto provavelmente já não cabe. Ao chegar numa delas:

| Depois da | Rodar | E então |
| --- | --- | --- |
| Task 3 (bloco A) | `make check-all` | `transform` cadastrável e testável pela interface |
| Task 6 (bloco B) | `make check-all` | Custo visível e `/runs` navegável — **a linha de corte da fase** |
| Task 12 (bloco C) | `make check-all` | Documento sobe, indexa e o agente busca |
| Task 13 (bloco D) | `make check-all` | Memória entre execuções |

**Retomada numa sessão nova:** ler o plano de conteúdo, achar o primeiro checkbox vazio,
conferir com `git log --oneline feat/fase-2..HEAD` que o último commit corresponde à última
tarefa marcada. Se os dois discordarem, o commit manda — ele é o que existe.

---

## As três decisões que ficaram para a execução

Não são pendências do planejamento; são coisas cuja resposta certa depende de ver o código
no lugar. Cada uma tem dono:

| Decisão | Onde | Recomendação |
| --- | --- | --- |
| Fila própria para a ingestão no Celery | Task 9 | Não nesta fase. Soft time limit próprio da task basta; separar filas só se paga com volume |
| Teto de corpo do route handler do Next contra os 20 MiB da §7.3.4 | Task 12a | Medir antes de assumir; o padrão do Next é menor |
| `data` sem tipo declarado em `_build_model` | Task 2, passo 2 | Verificar se o modelo gerado aceita objeto e lista; o fallback atual é `str` |

---

## Task 14: a verificação ao vivo

O roteiro está na Task 14 do plano de conteúdo. O que este plano acrescenta é a disciplina
em torno dele, porque a Fase 2 gastou a cota do provedor antes de terminar de verificar.

- [ ] **Desligar todo gatilho cron antes de começar.** Foi o cron de 1 em 1 minuto somado ao
  encadeamento que consumiu 20 requisições em minutos. Executar o roteiro com disparo manual,
  e só então religar o cron para o que precisa dele.
- [ ] **Escolher o provedor e o modelo aqui**, com a cota do dia à vista. O catálogo da Task 4
  torna essa escolha um select em vez de um palpite.
- [ ] **Ordenar o roteiro pelo custo de refazer.** `transform` com `source_step` primeiro — é
  a única parte cujo defeito invalidaria o desenho da Task 1, e a que gasta menos tokens.
  Memória por último: exige duas execuções completas do mesmo agente.
- [ ] **Registrar em `docs/2026-08-13-fase-3-verificacao.md`** no formato das duas anteriores:
  o que entrou, os desvios deliberados da spec, os defeitos que a verificação expôs, e o que
  fica para a Fase 4.

O documento de verificação não é acessório. Os três defeitos da Fase 2 — `MissingGreenlet` no
reenvio, `dict()` sobre um `Result`, `RunOut` sem as colunas de cadeia — nenhum deles apareceu
em teste com dublê, e os três estão escritos porque alguém rodou a coisa de verdade e anotou.

---

## Verificação deste plano

Ele está funcionando se, a qualquer momento:

1. `git log --oneline feat/fase-2..HEAD` lê como a coluna de commits da tabela acima, em ordem
2. Os checkboxes marcados no plano de conteúdo batem com esses commits
3. `make check` passa no `HEAD` — não só no último ponto de revisão
4. Cada migração nova subiu **e desceu** contra o Postgres do compose antes do commit que a
   contém

Se (1) e (2) discordarem, uma tarefa foi implementada sem marcar ou marcada sem implementar,
e as duas hipóteses valem uma conferida antes de seguir.

---

## Riscos

| Risco | Mitigação |
| --- | --- |
| Carimbo automático depois de 8 ou 10 portões | O relatório lidera pela decisão tomada, não pelo diff. E a Task 1 é a que mais merece leitura: o desenho do `ToolContext` sustenta as Tasks 2 e 10 |
| Sessão acaba no meio de um bloco | Checkboxes commitados são o estado; o commit é o desempate |
| `git log main..` devolvendo três fases | Revisar contra `feat/fase-2`, escrito acima |
| Cota do provedor acabando no meio da Task 14 | Cron desligado, roteiro ordenado pelo custo de refazer, provedor escolhido com a cota à vista |
| Migração que não desce | Portão `M` nas Tasks 7 e 13, antes do commit — precedente da Fase 2 |
| `main` seguir 40 commits atrás | Dívida assumida. Hora natural de pagar: merge das três fases ao fim desta |
