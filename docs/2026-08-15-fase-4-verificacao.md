# enxame — Fase 4: verificação

**Data:** 15/08/2026. **Branch:** `feat/fase-5`.

`docs/2026-08-14-fase-4-construcao.md` abre dizendo que a Fase 4 **não foi executada ao vivo em
nenhum momento** e lista nove itens sem observação. Este documento é o roteiro daquele
documento, rodado. Onze dos treze itens foram exercidos; os dois que faltam estão nomeados no
fim, com o motivo.

**O que a verificação encontrou:** quatro defeitos, todos invisíveis para as suítes. Três só
apareceriam ao vivo; o quarto foi achado lendo o código para planejar a Fase 5. Todos
corrigidos, cada um com teste antes.

---

## O roteiro

| # | Item | Resultado |
| --- | --- | --- |
| 1 | `0005` sobe, desce, sobe | ✅ as três colunas de teto somem no downgrade e voltam no upgrade |
| 2 | `make check-all` com a pilha de pé | ✅ 114 testes de integração, 862 unitários, web completo |
| 3 | `make seed` em base limpa, duas vezes | ✅ um de cada, gatilho desligado, `runs = 0` |
| 4 | As seis telas nos dois idiomas | ⛔ **não feito** — ver o fim |
| 5 | Editar um agente e executar | ✅ e achou o defeito nº 4 |
| 6 | Excluir sem histórico, recusar com, arquivar | ✅ 204 / 409 / arquivado |
| 7 | Teto de custo | ✅ aviso, pausa, retomada sem repausar |
| 8 | Cancelar pendente e em curso | ⚠️ pendente ✅; **em curso achou o defeito nº 2** |
| 9 | Worker morto no meio de uma ingestão | ✅ varredura e reprocessamento |
| 10 | Sondagem de modelo | ✅ e achou o defeito nº 4 |
| 11 | Painel contra a soma | ✅ bate exato nos três agentes |
| 12 | Trace no Langfuse | ⚠️ **achou o defeito nº 3**; funciona depois dele |
| 13 | Reconexão do `EventSource` | ⛔ **não feito** — ver o fim |

**Onde os testes de integração rodaram.** Num Postgres e num Redis descartáveis, não no banco da
instância. A suíte escreve com nomes únicos e não limpa nada — 114 testes deixariam mais de cem
ferramentas `get_order_ab12cd34ef` na interface de quem opera. O `make test-integration` do
Makefile aponta para `localhost:5432`, que é o banco da aplicação; vale saber disso antes de
rodá-lo numa instância com dados.

---

## Os quatro defeitos

### 1. O domínio não conseguia segurar um agente arquivado

`domain/models.py` declarava `status: Literal["active", "paused"]`. A Fase 4 levou `archived`
para a coluna, para o schema da API e para **todos** os gates de recusa — menos para essa linha.
E `to_agent` repassa a coluna direto (`db/repositories.py:109`), com `DbRunStore.load` chamando
`to_agent` (`db_run_store.py:72`).

Consequência: uma execução já enfileirada para um agente arquivado depois falhava com
`ValidationError` do Pydantic em vez da recusa limpa. E o ramo de `run_executor.py:150` que
`refusal_for` existe para servir era **inalcançável pelo worker** — `to_agent` nunca conseguia
produzir um agente `archived` para ele recusar. O teste que cobria esse ramo atribuía
`agent.status = "archived"` depois de construir o objeto, contornando a validação; era o
sintoma, escrito no próprio teste.

Corrigido em `38acbf3`. O teste que atribuía passou a construir.

### 2. Cancelar uma execução em curso gravava `failed`

A rota grava `cancelled` e revoga a task com `terminate`. O SIGTERM levanta algo que descende de
`BaseException`, então nenhum `except` do `RunExecutor` casa e o `finally` grava o estado padrão
com que a execução começou — `failed`, com `"the run ended without reporting an outcome"`.
`RunRepository.finish` escrevia sem condição, então isso caía **depois** do cancelamento e o
substituía.

Do ponto de vista de quem opera: aperta cancelar, a API responde `cancelled`, e um segundo
depois a linha diz `failed` culpando nada que ele fez.

`_cancel_update` recusa sobrescrever uma execução terminada desde a Fase 4 — o docstring dele
enuncia o princípio. Faltava a mesma guarda do outro lado. Corrigido em `3d918e7`, com teste de
integração contra o Postgres real: um dublê de sessão não avalia cláusula nenhuma, que é a lição
que a própria Fase 4 registrou ao pegar um mutante assim.

### 3. O tracing estava inerte, e em silêncio

| Peça | Versão | Consequência |
| --- | --- | --- |
| SDK Python `langfuse` | 4.14.4 | Exporta por OTLP para `/api/public/otel/v1/traces` |
| Imagem `langfuse/langfuse:2` | 2.95.11 | Esse endpoint responde **404** |

O handler era construído, autenticava, e o worker alcançava o servidor. Nenhum trace chegava. O
`try` de `build_callbacks` cobre só a **construção**; a exportação falha depois, numa thread de
fundo. Por isso `docker compose config` validava e a F4.5 parecia entregue.

Fixar o SDK em 2.x não é possível: ele importa `langchain.callbacks.base` e `langchain.schema.*`,
que o langchain 1.x removeu — testado, não suposto. Então o acerto foi do lado do servidor:
`langfuse/langfuse:3`, ao preço de ClickHouse, um Redis próprio e MinIO. O profile de tracing foi
de dois contêineres para seis, e o comentário no `docker-compose.yml` registra que as duas
versões viajam juntas.

Corrigido em `4aefbce`. Depois dele, um trace real: `LangGraph`, 3 observações, US$ 0,001065. O
banco da v2 migrou e as chaves do projeto sobreviveram.

### 4. O catálogo oferecia um modelo que a chave não alcança

`gemini-2.5-flash` está em `PROVIDERS`, o formulário o oferece, e o Google responde *"no longer
available to new users"*. Descoberto editando um agente (item 5) e confirmado sondando os seis
modelos do catálogo (item 10) — é o único dos seis que a chave não alcança.

É exatamente a classe de falha que a verificação da Fase 3 chamou de urgência nº 1 e que a
Fase 4 respondeu com a rota de sondagem. A rota funciona: reporta `reachable: false` com as
palavras do fornecedor. Só que ela é **consultiva** — alguém precisa lembrar de apertar.

Agora o cadastro e a edição fazem a mesma pergunta antes de gravar, e só quando o par
provedor/modelo é o que está sendo escrito: renomear um agente não gasta sondagem. Corrigido em
`d3922d9`, com `model_unreachable` traduzido nos dois dicionários.

O custo assumido por escrito: um fornecedor **fora do ar** também recusa a edição. Isto não
distingue "sua chave não tem direito a este modelo" de "o fornecedor está inalcançável agora", e
dos dois erros possíveis, recusar uma edição que alguém repete é o mais barato.

---

## Uma afirmação retirada

Durante o item 9 registrei um quinto defeito: que um documento reprocessado mais de uma hora
depois do upload seria varrido para `worker_lost` no meio de uma ingestão legítima, porque o
cutoff é medido de `created_at` (o upload) e o `reingest` não reinicia esse relógio.

**A metade factual está certa e a conclusão estava errada.** O docstring de
`_sweep_documents_update:993` já registra a escolha e a defende: *"um documento varrido enquanto
um worker ainda o embeda é marcado `failed` e depois tem o resultado real escrito por cima"*.
Testado: com `created_at` recuado 90 minutos, o reprocessamento chegou a `ready` com 2001 chunks.
Eu tinha visto a marcação transitória e parado de olhar. Nada foi mexido ali.

---

## O que os itens mostraram, em detalhe

**Item 7 — teto de custo, o item que nunca tinha rodado.** Teto de 0,34¢ num agente com 0,2108¢
gastos: a execução seguinte levou o mês a 0,2908¢, acima dos 80% (0,272¢), e o aviso
`agent.cost_cap_warning` saiu com `cap_warned_month` gravado. A seguinte cruzou o teto e o agente
foi para `paused` / `monthly_cost_cap`. Executar pausado: 409 `agent_not_active`. `resume`
gravou `cap_override_month = 2026-08`, e a execução seguinte **passou sem repausar** — que é a
D2 inteira, e o que fazia o botão durar uma execução se não existisse.

`AgentOut` não publica `cap_warned_month` nem `cap_override_month`. Não é defeito; é o motivo de
a conferência ter sido feita no banco.

**Item 9 — worker morto na ingestão.** Documento de 1,5 MB, worker morto com ele em `processing`,
documento preso. A varredura o marcou `failed | worker_lost` e o botão de reprocessar releu o
arquivo do volume: `ready`, 2001 chunks. O cutoff real é `2 × 1800 s` = uma hora, então a linha
foi envelhecida para a varredura rodar sem esperar; a varredura, a transição e o reprocessamento
são reais, só o relógio foi sintético.

**Item 11 — painel.** `GET /stats/overview?month=2026-08` bate exatamente com um `GROUP BY`
direto na tabela, nos três agentes: custo, tokens e contagem por status. O agente arquivado
aparece com o histórico preservado.

**Memória, que a construção listou como não observada.** Depois de quatro execuções, o sumário do
agente lia: *"Responds with bird names (previously CANARIO, and most recently ANDORINHA)"* — o
`update_agent_memory` acumulando de verdade, com o custo atribuído à execução de origem.

---

## O que continua sem observação

1. **A interface nunca foi aberta** (item 4). Continua exatamente como a construção da Fase 4
   deixou: as seis telas compilam, passam no `next build`, e ninguém as viu renderizadas em
   nenhum dos dois idiomas. A extensão de browser não estava conectada nesta sessão.
2. **A reconexão do `EventSource`** (item 13). Segue sendo a única parte da Fase 1 cujo mecanismo
   central nunca foi observado.

Os dois precisam de um browser e de alguém olhando. São o resto do roteiro.

---

## Artefatos deixados na instância

Nomeados para serem reconhecíveis, e deixados de propósito — apagá-los era exclusão de dados que
não me cabe decidir:

| O quê | Nome | Situação |
| --- | --- | --- |
| Agente | `verificacao-fase-4` | 10 execuções, teto de 0,34¢, override de agosto |
| Base | `verificacao-fase-4-base` | 2 documentos: `doc-grande.md` (2001 chunks) e `doc-verificacao.md` (49) |

O agente não pode ser excluído (tem histórico); arquivar é o caminho. A base pode ser excluída
pela interface.
