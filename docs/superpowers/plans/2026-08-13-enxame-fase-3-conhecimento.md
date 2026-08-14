# enxame — Fase 3: Conhecimento, memória e `transform` — Plano de Implementação

> **Para trabalhadores agênticos:** SUB-SKILL OBRIGATÓRIA: use superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans para implementar este plano tarefa a tarefa. Os passos usam sintaxe de checkbox (`- [ ]`) para rastreamento.

## Contexto

As Fases 1 e 2 entregaram um agente que executa e um agente que executa **sozinho**. O que
falta para ele ser útil sobre um domínio específico é o que a Fase 3 traz: memória entre
execuções, documentos que ele possa consultar, e computação determinística sobre dados que
ele não precisa ler.

Entregas **F3.1 a F3.8** da §8.1 da spec (`docs/superpowers/specs/2026-08-09-enxame-design.md`
v2.1), referências §4.2.3, §4.5, §5.3, §5.4, §7.3.3.

Sobem junto três dívidas que `docs/2026-08-13-fase-2-verificacao.md` listou como urgentes, pelo
mesmo critério que levou os `PATCH` na Fase 2 — o código que elas tocam é o código que esta
fase já vai abrir:

| Item | Por que agora |
| --- | --- |
| 8 — custo por execução | `runs.cost_cents` continua sem escritor, e esta fase acrescenta **duas** novas fontes de gasto (embeddings e sumarizador) que ninguém contabilizaria |
| 3 — validar `model` contra o provedor | O `ProviderSpec` vai ser aberto de qualquer forma para o `cheap_model` do sumarizador |
| 6 — paginação em `/runs` | O cap global de 50 sem cursor já deixou a lista ilegível na verificação anterior; testar busca semântica gera mais execuções ainda |

**Fora de escopo:** teto mensal de custo e auto-pausa (F4.2), dashboard (F4.4), Langfuse
(F4.5), `make seed` (F4.6) e subagentes (Fase 5). Este plano escreve `cost_cents`; **não**
escreve a governança que o consome.

**Tamanho.** É a maior fase do projeto: 14 tarefas contra as 8 da Fase 2. A linha de corte
natural, se precisar, é depois da Task 6 — `transform`, custo e paginação formam um bloco
demonstrável por si só.

---

## O que a base já deixou pronto, e o que ela impede

Ler antes de começar. Quatro fatos mudam o desenho:

1. **`pgvector/pgvector:pg16` já é a imagem do Postgres** e o volume `kb_files` já está montado
   em `/data/files` nos serviços `api` e `worker`. A Fase 1 antecipou isso; falta o
   `CREATE EXTENSION vector` na migração.
2. **`jmespath` já é dependência**, usada por `HttpToolExecutor._extract` para `response_path`.
   O `transform` não traz biblioteca nova.
3. **`ToolDispatcher` já é despacho por `kind`** (`adapters/tool_dispatch.py`), com o comentário
   que antecipa `transform` na Fase 3. Registrar mais uma entrada no mapa é literalmente o que
   falta — nada acima dele aprende sobre o tipo novo.
4. **`StepType.RETRIEVAL` já existe** em `domain/events.py` e nada o emite.

E três coisas que a base **impede** hoje, cada uma resolvida por uma tarefa abaixo:

- `AgentRuntime.stream(agent, user_input)` **não recebe `run_id`**. O `transform` precisa dele
  para resolver `source_step`, e a §3.5.3 já descreve a corrotina encapsulando `(tool, run_id)`.
- **Nenhum executor tem acesso ao banco.** `HttpToolExecutor` é adapter puro. `transform` e a
  busca semântica precisam ler `run_steps` e `chunks_*`.
- **O proxy do web corrompe upload binário.** `apps/web/src/app/api/[...proxy]/route.ts` lê o
  corpo com `await request.text()` e fixa `content-type: application/json`. Um multipart passa
  por ali sem o boundary e com os bytes decodificados como texto. Não é ajuste fino: o upload
  simplesmente não funciona.

---

## Quatro decisões que a spec não fecha

Resolver antes de implementar; cada uma muda código.

### D1 — Como o `run_id` chega ao executor

A opção de amarrar o `run_id` no construtor do dispatcher (um dispatcher por execução) parece
mais barata, mas `POST /tools/{id}/test` constrói um dispatcher **sem execução nenhuma** — e
um `transform` testado ali só pode usar `data` inline. Amarrar no construtor esconde essa
diferença atrás de um `None` implícito.

**Recomendação:** um terceiro parâmetro explícito.

```python
@dataclass(frozen=True)
class ToolContext:
    run_id: str | None = None

async def execute(self, tool: Tool, payload: dict, context: ToolContext) -> ExecutionResult
```

`HttpToolExecutor` ignora. `TransformExecutor` recusa `source_step` quando `run_id is None`,
com mensagem dizendo que fora de uma execução só há `data` inline. Muda a assinatura de
`ToolExecutor`, `KindExecutor`, `build_structured_tools`, `build_graph`, `LangGraphRuntime.stream`,
`AgentRuntime` e os dublês em `tests/fakes.py` — é uma tarefa mecânica larga, e é o preço de
manter o dispatcher sem estado.

### D2 — Executor com banco: sessão emprestada ou fábrica de sessão

`DbRunStore` empresta a sessão do chamador, e o precedente é bom — mas **não serve aqui**. O
`ToolNode` do LangGraph executa ferramentas **em paralelo** (a §7.1 já cobre "ferramentas em
paralelo" como caso de teste), e `AsyncSession` não é segura para uso concorrente: duas chamadas
`transform` simultâneas na mesma sessão dão `IllegalStateChangeError` de dentro do SQLAlchemy,
sem nomear nada que leve ao ponto certo.

**Recomendação:** executores com banco recebem a **fábrica** (`async_sessionmaker`) e abrem sessão
curta por chamada. Escrever isso em comentário no módulo, porque a alternativa parece
economia e é corrida.

### D3 — O timeout de 1 s da expressão JMESPath (§7.3.3)

`asyncio.wait_for(asyncio.to_thread(jmespath.search, ...), 1.0)` devolve o controle em 1 s e
**deixa a thread queimando um núcleo para sempre**. Não existe interrupção de código Python
síncrono sem matar o processo. Com `--concurrency=2` e o pool padrão de threads, algumas
expressões patológicas esgotam o pool e o worker para de executar ferramenta nenhuma.

| Opção | A favor | Contra |
| --- | --- | --- |
| Thread + `wait_for` | Simples; o chamador é liberado | A thread vaza; o teto é o tamanho do pool |
| `ProcessPoolExecutor` | Realmente matável | Pickle dos dados + startup de processo por chamada |
| Limitar a **entrada** | Ataca a causa: expressão patológica precisa de coleção grande | Não cobre expressão aninhada sobre coleção pequena |

**Recomendação:** thread + `wait_for` **e** um teto de entrada (`TRANSFORM_MAX_INPUT_BYTES`,
256 KiB, mesmo número da saída). E escrever no módulo, sem eufemismo, que o 1 s libera o
chamador e não a CPU — é a diferença entre um limite documentado e um limite imaginado.

### D4 — Catálogo de modelos: recusar ou avisar (item 3)

Um catálogo fixo recusa hoje o modelo que o fornecedor lançou ontem. Mas o modo de falha atual
já custou duas execuções reais: `provider: anthropic, model: gemini-2.5-pro` é aceito com 201 e
falha como `404 NOT_FOUND` dentro do worker, minutos depois.

**Recomendação:** `ProviderSpec.models: frozenset[str]`, publicado em `GET /providers`, e o
formulário vira **select em vez de campo de texto** — o que mata a classe de erro na origem, não
na validação. A API recusa por nome, listando os conhecidos. Sem escape hatch: o deployment é
auto-hospedado e acrescentar um modelo é uma linha no registro.

---

# Bloco A — A ferramenta `transform` (F3.7, F3.8)

## Task 1: `run_id` até o executor (D1)

**Arquivos:** `domain/protocols.py`, `adapters/tool_dispatch.py`, `adapters/http_tool.py`,
`graph/tools.py`, `graph/builder.py`, `adapters/langgraph_runtime.py`,
`services/run_executor.py`, `tests/fakes.py`

- [x] **Passo 1: `ToolContext` no domínio, e a assinatura nova em todos os protocolos**

Mecânico e largo. O objetivo é que a suíte inteira continue verde com `HttpToolExecutor`
ignorando o contexto — nenhum comportamento novo nesta tarefa.

Ficou em `domain/protocols.py`, e não em `models.py`: é o tipo de um parâmetro que o
protocolo declara ali mesmo, e `models.py` guarda o que é persistido ou validado a partir
de entrada do usuário, que isto não é. O parâmetro é **obrigatório**, sem default — não há
verificador estático neste projeto, então um default seria a única coisa que ninguém pegaria.

- [x] **Passo 2: `stream(agent, user_input, run_id)`**

`RunExecutor.execute` já tem o `run_id`; ele só não o passava adiante. Atualizar
`FakeAgentRuntime` em `tests/fakes.py` junto.

O `run_id` é **argumento**, não estado da instância: um runtime sobrevive a uma execução, e
um id guardado seria o segundo estado por execução a zerar — o que falha em silêncio, porque
um id velho não produz resposta errada, produz um `transform` lendo os passos da execução
anterior. Coberto por teste.

- [x] **Passo 3: Commit** — `refactor: thread the run id down to the tool executors`

## Task 2: `TransformExecutor` (F3.7)

**Arquivos:** `domain/models.py` (`TransformToolConfig`), `adapters/transform_tool.py`,
`services/step_reader.py`, `db/repositories.py`

- [x] **Passo 1: Testes primeiro**, um por linha da tabela da §4.2.3 mais os limites da §7.3.3:

| Caso | Comportamento exigido |
| --- | --- |
| `data` inline | Avalia contra `{"data": <origem>}` |
| `source_step` | Lê `run_steps.payload` do ordinal, na **execução corrente** |
| Ambos, ou nenhum | Erro de validação — são mutuamente exclusivos |
| `source_step` de outra execução | Recusado **antes** da avaliação. É fronteira de isolamento |
| `source_step` sem `run_id` (rota de teste) | Erro acionável dizendo que só `data` serve fora de uma execução |
| Passo inexistente ou sem payload utilizável | Erro acionável; o agente corrige o ordinal |
| Saída > `max_output_bytes` | Truncada, com marcação explícita |
| Entrada > `TRANSFORM_MAX_INPUT_BYTES` | Erro, sem avaliar (D3) |
| Expressão patológica | Erro por timeout de 1 s (D3) |
| Expressão inválida | Recusada **no cadastro**, não na primeira execução |

Nenhum desses casos levanta exceção: o contrato do `KindExecutor` é reportar, não levantar (I1).

- [x] **Passo 2: `input_schema` fixo**

Para `kind='transform'` a plataforma **gera** o schema (§4.2.3) e ignora o que vier no corpo —
`{source_step: integer, data: any}`. Cuidado: `graph.tools._build_model` faz fallback para `str`
num tipo desconhecido, e `data` não declara tipo. Verificar que o modelo gerado aceita objeto e
lista, não só string; se não aceitar, `JSON_TO_PYTHON` precisa de um caminho para "sem tipo".

Confirmado: **não aceitava**. `definition.get("type", "string")` lia "sem tipo" como string, o
que recusaria toda lista e todo objeto vindos de um passo anterior. O fallback foi separado em
dois casos que só *pareciam* um: tipo **não reconhecido** continua virando `str` (é erro de
cadastro, e um campo permissivo deixa a chamada chegar a quem sabe dizer o que houve); tipo
**não declarado** vira `Any`, porque foi o que o schema disse.

`ToolCreate.input_schema` passou a ser opcional — sem isso o formulário da Task 3 não teria como
omitir o campo. E a substituição virou `model_validator`, não `field_validator`: o Pydantic não
roda validador de campo sobre um default, então um corpo que simplesmente omite `input_schema`
não passaria por validador nenhum, e uma ferramenta `http` seria gravada com `None`.

- [x] **Passo 3: `StepReader`**, porta estreita no espírito de `RunStore`:

```python
async def payload_at(self, run_id: str, ordinal: int) -> dict[str, Any] | None
```

Implementação sobre `RunRepository`, com fábrica de sessão e não sessão (D2). O `WHERE` casa
`run_id` **e** `ordinal` — a restrição de isolamento é a cláusula da query, não uma checagem
depois de ler.

- [x] **Passo 4: Registrar no dispatcher** — `tasks/runs.py` e `api/routes/tools.py`, os dois
  lugares que constroem `ToolDispatcher`. O de `tools.py` passa `ToolContext()` vazio.

O mapa de executores virou `build_dispatcher(steps)` em `adapters/tool_dispatch.py`, escrito uma
vez. Com um `kind` só os dois lugares podiam divergir sem consequência; com dois, uma rota de
teste sem `transform` responderia "kind not supported in this version" para uma ferramenta que a
interface acabara de aceitar. O `StepReader` **concreto** entra como argumento em vez de o
`build_dispatcher` construí-lo a partir de uma fábrica de sessão: ele mora em `services/`, e um
adapter alcançando aquele pacote inverteria a dependência que a camada existe para manter.

- [x] **Passo 5: Commit** — `feat: add the transform tool kind`

**Uma decisão que a spec não fecha, tomada aqui:** o que é a *origem* quando se aponta um
`source_step`. Um passo `tool_result` guarda a resposta como string JSON em `content`, junto com
escrituração que a expressão não usa. Entregar o envelope obrigaria toda expressão a começar em
`data.content` e ali encontrar uma string que o JMESPath não abre — o que inutilizaria o tipo
justamente no caso principal, transformar o que uma ferramenta HTTP devolveu. Então o `content` é
desembrulhado e parseado. E um passo cuja chamada **falhou** é recusado em vez de desembrulhado:
seu conteúdo é uma mensagem de erro, e uma agregação sobre mensagem de erro devolve `null`, que o
modelo lê como "não havia nenhum" — resposta errada com cara de certa.

## Task 3: Formulário sensível ao `kind` (F3.8) — **feito**

**Arquivos:** `apps/web/src/app/tools/tool-form.tsx`, `src/lib/forms.ts`

O que é testável mora em `src/lib/forms.ts` — é o padrão da casa, e é o que permite testar sem
jsdom. Campos de `http` e de `transform` não se sobrepõem: um tem URL, headers e auth; o outro
tem editor de expressão e nada mais. O `input_schema` some do formulário quando o kind é
`transform`, porque a plataforma o gera.

**Validação da expressão no cadastro** é do backend (`ToolCreate`), não do navegador: é a mesma
compilação que a Task 2 faz, e duplicá-la em JS criaria duas gramáticas divergentes.

- [x] `ToolDraft` ganhou `kind` e `expression`; um rascunho para os dois tipos, como o
  `TriggerDraft` já faz para três. `toolFromDraft` lê **só** os campos do tipo escolhido — as
  caixas JSON que o `transform` não renderiza guardam o que quer que tivessem, e parseá-las
  recusaria um `transform` por um config HTTP malformado que o operador nem vê.
- [x] O corpo de um `transform` **omite** `input_schema` em vez de mandar `{}`: um objeto vazio
  seria recusado por `validate_input_schema`, o que o operador leria como cadastro errado dele.
- [x] A expressão inválida viaja e volta como 422 do servidor, por decisão — ver acima.

**Um defeito que esta tarefa achou e consertou, fora do previsto:** a caixa **Testar** de um
`transform` nascia num estado de erro permanente. `blankInputFor` preenchia todas as propriedades
do schema, e as duas do `transform` são **mutuamente exclusivas** — o padrão gerado era
`{"source_step": 0, "data": ""}`, exatamente a combinação que o executor sempre recusa. Pior:
`source_step` nunca pode funcionar naquela página, porque a rota de teste roda a ferramenta sem
execução em volta. Agora começa em `{"data": []}`.

---

# Bloco B — Registro de provedores e custo

## Task 4: Catálogo de modelos e `cheap_model` (item 3, prepara F3.5) — **feito**

**Arquivos:** `adapters/chat_models.py`, `api/routes/providers.py`, `api/schemas.py`,
`apps/web/src/app/agents/agent-form.tsx`

`ProviderSpec` ganha dois campos:

```python
models: frozenset[str]          # o catálogo — D4
cheap_model: str                # compressão, não raciocínio (§5.3)
```

Anthropic: `claude-haiku-4-5`. Google: `gemini-2.5-flash`. O sumarizador da Task 13 lê daqui, e
por isso a memória nunca fica indisponível por o deployment não ter a chave do provedor errado —
que é exatamente o que a leitura literal da §5.3 (`claude-haiku-4-5` fixo) produziria.

`GET /providers` publica `models`; o formulário vira select (D4). Manter o `configured: bool` do
`ProviderOut` como está — ele é o motivo de a rota não ter campo capaz de conter uma chave.

- [x] IDs Anthropic vindos do skill `claude-api` (13/08/2026); IDs Google de
  `ai.google.dev/gemini-api/docs/models` (13/08/2026). Fonte e data citadas no registro, para
  que o próximo leitor **confira** em vez de confiar. Só modelos de chat: os dois fornecedores
  publicam embeddings, imagem, TTS, vídeo e robótica, e nenhum serve um turno de agente.
- [x] `cheap_model`: `claude-haiku-4-5` e `gemini-3.5-flash-lite`. Três testes parametrizados
  sobre o registro exigem que `default_model` e `cheap_model` estejam **dentro** de `models`, e
  que os catálogos de dois provedores sejam disjuntos.
- [x] `AgentCreate` ganhou `model_must_belong_to_the_provider` — `model_validator`, não
  `field_validator`: a checagem precisa dos dois campos, e ler `provider` de `info.data` puliria
  a checagem justamente quando `provider` falhou, que é quando o modelo errado é mais provável.

**Um defeito que esta tarefa achou e consertou, fora do previsto.** Os três defaults do código
(`Settings.default_model`, `ProviderSpec` do google, `Agent.model`) apontavam para
`gemini-2.5-pro` — o modelo que a §3 do doc de melhorias registra respondendo **404**. O `.env`
real já rodava `gemini-3.5-flash`, e o teste que "pina os três juntos" passava porque o `.env`
sobrescreve em runtime. Ou seja: o default publicado era um valor que ninguém usava e nada
servia, e um deployment novo que copiasse o `.env.example` nasceria quebrado. Os três (mais
`db/models.py`, `.env.example` e seis arquivos de teste) foram alinhados em `gemini-3.5-flash`.

E `gemini-2.5-pro` ficou **fora** do catálogo, apesar de o Google ainda documentá-lo como
estável: um catálogo que oferece um modelo que este projeto já viu falhar faz o oposto do que
existe para fazer. Readmiti-lo é uma linha, e o comentário no registro diz isso.

## Task 5: Preços e `cost_cents` (item 8, antecipa F4.1) — **feito**

**Arquivos:** `domain/pricing.py`, `db/repositories.py`, `services/db_run_store.py`,
`services/run_executor.py`

- [x] **Passo 1: `domain/pricing.py`** — centavos por milhão de tokens, por modelo. Fórmula da §5.5:

```
custo = (entrada × taxa_entrada
       + leitura_cache × taxa_entrada × 0.1
       + saída × taxa_saída) / 1_000_000
```

- [x] **Passo 2: O modelo precisa chegar ao acumulador**

`RunRepository.accumulate_usage(run, event)` não sabe qual modelo gerou os tokens, e carregar o
agente por evento é uma query por passo. O `RunExecutor` **já tem** o agente — ele o carregou. A
correção é passar o modelo pela borda que já existe: `store.accumulate_usage(run_id, event, model)`.

- [x] **Passo 3: Modelo sem preço na tabela**

Custo zero e um `WARNING` nomeando o modelo — nunca uma exceção. Um preço faltando é a tabela
desatualizada, e derrubar uma execução por causa disso é trocar o trabalho pelo relatório sobre
ele. O aviso é o que faz alguém atualizar a tabela.

- [x] **Passo 4:** `RunOut` publica `cost_cents`; a página da execução mostra tokens e custo no
  rodapé, como a §6.4 descreve.

**Decisões que a spec não fecha:**

- **`Decimal`, não `float`.** O custo é acumulado por evento numa coluna `NUMERIC(12,4)`;
  ponto flutuante binário não guarda um décimo exato, e a diferença cresce com quantos eventos
  a execução teve. `cost_cents` é publicado como **string** pela mesma razão — JSON não tem
  tipo decimal, e serializar por número arredondaria um valor exato dos dois lados do fio.
- **Preço por evento, não no total ao final.** Uma execução ainda em curso passa a ter um custo
  legível, e uma execução cujo worker morreu já gastou dinheiro que o cálculo final nunca teria
  feito.
- **`changes_on` na tabela de preços.** Os dois fornecedores estão em promoção com data
  publicada de término (`gemini-3.6-flash` até 31/12/2026; a intro do `claude-sonnet-5` até
  31/08/2026). Como comentário, essa data passa e os números ficam calados e errados; como
  campo, um teste falha no dia — é o alarme que torna uma tabela estática defensável. Para o
  `claude-sonnet-5` gravei a tarifa **cheia**, não a de introdução: este número vira a entrada
  do teto mensal da Fase 4, e um teto alimentado por subestimativa não é um teto.
- **Um teste caminha o catálogo da Task 4 e exige preço para cada modelo.** São duas listas
  mantidas à mão sobre os mesmos modelos, e o desacordo é silencioso na direção que importa:
  um modelo que o formulário oferece mas a tabela não conhece roda, custa dinheiro e reporta
  zero — que se lê como grátis, não como sem preço.

**Um defeito encontrado ao implementar:** `run.cost_cents` chega `None` numa linha ainda não
flushada — o default é do servidor, exatamente como `provider_params` e `chain_depth`, que a
base já documenta em dois lugares. `Decimal(None)` é `TypeError` de dentro da camada de dados.
Guardado com `or 0`.

## Task 6: Paginação com cursor em `/runs` (item 6) — **feito**

**Arquivos:** `db/repositories.py`, `api/routes/runs.py`, `api/schemas.py`,
`apps/web/src/lib/runs.ts`, `src/app/page.tsx`

Cursor sobre `(created_at, id)` conforme §4.1, `limit` padrão 50 e máximo 200, `next_cursor` no
corpo. O par ordenado importa: `created_at` sozinho pula ou repete linhas quando duas execuções
nascem no mesmo microssegundo — o que um tick que dispara três gatilhos vencidos produz.

O filtro por `agent_id` passa a ser do **banco**, não do cliente. Hoje filtrar no cliente mostra
zero execuções de um agente assim que houver 50 mais recentes de outros.

- [x] Cursor **opaco** (base64 de `(created_at, id)`), em `api/pagination.py`. Opaco para que
  nada fora aprenda a montar um: quem montasse estaria dependendo da chave de ordenação da
  query, e no dia em que ela mudar todo cliente assim quebra sem este lado detectar.
- [x] Cursor que a API não emitiu → **400**, não "começa do início". Começar do início entrega a
  primeira página de novo a quem está seguindo `next_cursor` — um laço infinito que parece
  software funcionando.
- [x] A comparação é de **tupla de linha** (`(created_at, id) < (…, …)`), não a expansão
  `a < x OR (a = x AND b < y)`. Significam o mesmo; a forma de tupla é uma expressão que o
  planejador casa com índice composto, e não dá para errar sutilmente como a expansão dá.
- [x] `has_more` vem de pedir **uma linha a mais** que o limite. Evita `COUNT` sobre uma tabela
  que só cresce, e evita a outra resposta barata — "página cheia significa que há mais" — que
  entrega cursor para uma página vazia toda vez que a última página está exatamente cheia.
- [x] Sem `total`. Contar custa uma varredura por página e o número está velho antes de a
  resposta ser escrita; "há mais?" se responde de graça. Perde-se a barra de progresso;
  ganha-se uma lista que dá para percorrer até o fim.
- [x] Paginação **server-side por URL** (`?cursor=`), não botão com estado no cliente: a página
  do agente continua server component, e o link é compartilhável, sobrevive a reload e funciona
  com o botão voltar de graça.

**Duas notas sobre o que ficou de fora.** A home não lista execuções — isso é o dashboard da
Fase 4 — então o único consumidor era a página do agente, menos do que a lista de arquivos do
plano sugeria. E **não** foi criado índice para a chave `(created_at, id)` da listagem sem
filtro: `idx_runs_agent_created` cobre o caso filtrado, e um índice novo é migração numa tarefa
sem portão `M`. Fica registrado como melhoria se a tabela crescer.

**Uma correção de desenho no meio da tarefa:** `list` devolvia `tuple[list[RunRow], bool]`, e
isso quebrou nove chamadores nos testes de integração. Virou `RunPage(rows, has_more)` — par
nomeado em vez de tupla nua, porque `rows, has_more = repo.list(...)` põe o significado da
segunda metade no nome da variável do chamador, onde o leitor tem de confiar em vez de conferir,
e onde as duas podem ser trocadas sem nada reclamar.

---

# Bloco C — Conhecimento (F3.1 a F3.4, F3.6)

## Task 7: Schema de conhecimento (F3.1) — **feito**

**Arquivos:** `db/models.py`, `alembic/versions/0003_knowledge.py`

`CREATE EXTENSION IF NOT EXISTS vector` primeiro — a imagem carrega o pgvector, o banco ainda
não tem a extensão criada.

Tabelas `knowledge_bases`, `documents` e `chunks_384` / `chunks_768` / `chunks_1536` conforme
§4.5, as três geradas pelo mesmo laço de template na migração. A de 768 nasce sem modelo que a
escreva, e é de propósito: o template torna a terceira gratuita, e a alternativa é uma migração
por modelo novo. Índice HNSW `vector_cosine_ops` em cada.

Seguir os desvios que a Fase 2 registrou: `TEXT` com `CHECK` em vez de `CREATE TYPE ... AS ENUM`,
para `document_status`. Duas grafias do mesmo vocabulário num schema é o que aquela decisão
evitou, e vale igual aqui.

`upgrade` e `downgrade` verificados contra o Postgres do compose.

- [x] `CREATE EXTENSION IF NOT EXISTS vector`. A imagem carrega o pgvector, mas extensão é
  **por banco** — nada tinha criado. `IF NOT EXISTS` para que reaplicar num banco onde já
  existe não seja erro.
- [x] `pgvector>=0.3` entrou no `pyproject.toml` — só o tipo `VECTOR(n)` para o SQLAlchemy e o
  codec do asyncpg. A extensão continua sendo do banco.
- [x] Cinco tabelas: `knowledge_bases`, `agent_knowledge_bases`, `documents` e os três
  `chunks_*`, com índice HNSW `vector_cosine_ops` em cada. `agent_knowledge_bases` entrou aqui
  porque tabela é schema, e schema é da tarefa de schema.
- [x] Portão `M` cumprido **duas vezes**: uma com o schema vazio e outra com nove bases e
  documentos populados pelos testes. Desce exatamente as cinco tabelas e devolve o schema à
  forma da Fase 2.

**Duas decisões além do que a §4.5 pede:**

- **`CHECK` em `embedding_dim`.** A spec não pede. É o valor de que todo leitor deriva um
  **nome de tabela**, então um número sem tabela por trás seria aceito calado e apareceria como
  `relation "chunks_1024" does not exist` de dentro de uma busca — mensagem sobre o schema para
  um defeito que é de uma linha.
- **A extensão não é derrubada no `downgrade`.** É do banco inteiro, não desta migração: outro
  schema pode estar usando, um deployment pode tê-la criado antes desta migração existir, e
  derrubá-la levaria junto toda coluna `vector` do banco. Deixar custa uma linha de catálogo.

**Um achado ao testar:** SQL cru (`text(...)`) devolve o vetor como **string** — o codec do
pgvector está registrado no *tipo* SQLAlchemy, não na conexão. Um teste que lesse por ali
compararia texto que apenas parece certo. A asserção passou a ser pela coluna mapeada, que é o
caminho que a produção toma.

## Task 8: Protocolo `Embedder` e as duas implementações (F3.3) — **feito**

**Arquivos:** `domain/protocols.py`, `adapters/embedders.py`, `pyproject.toml`, `Dockerfile`,
`.env.example`

- [x] **Passo 1: O protocolo**, no espírito dos que já existem:

```python
class Embedder(Protocol):
    dimensions: int
    async def embed_passages(self, texts: list[str]) -> list[list[float]]: ...
    async def embed_query(self, text: str) -> list[float]: ...
```

**Dois métodos e não um, e é o ponto da tarefa.** Os modelos E5 exigem `query: ` na consulta e
`passage: ` no chunk; omitir degrada a qualidade **em silêncio** e é o erro mais comum com essa
família (§5.4.2). Com um método só, o prefixo vira responsabilidade do chamador e some na
primeira refatoração. Com dois, o modelo é a única coisa que sabe da sua própria convenção.
Coberto por teste nos dois sentidos, como a §7.1 exige.

- [x] **Passo 2: `fastembed`** — ~~`intfloat/multilingual-e5-small`~~, 384 dims. Import **dentro** da
  função construtora, como `ProviderSpec.build` já faz: `onnxruntime` não pode entrar no processo
  que responde `/health`.

- [x] **Passo 3: O modelo baixado na build da imagem**, não no primeiro uso. CA1 diz que
  `docker compose up` sobe sem passo manual — tecnicamente o download automático satisfaz isso, e
  na prática entrega uma primeira ingestão que trava dois minutos sem dizer por quê, e que falha
  numa máquina sem rede. Uma linha no `Dockerfile` instanciando o `TextEmbedding` com
  `FASTEMBED_CACHE_PATH` dentro da imagem resolve os dois.

- [x] **Passo 4: OpenAI** — `text-embedding-3-small`, 1536 dims, via SDK `openai` direto e **não**
  `langchain-openai`: o que se precisa é `embed(texts) -> list[list[float]]`, e a abstração do
  LangChain aqui só traria superfície. `OPENAI_API_KEY` é **opcional** — ausente, a base não pode
  ser criada com esse provedor e a interface não o oferece, exatamente como `configured_providers`
  já faz para os modelos de chat.

## Task 9: Ingestão (F3.2) — **feito**

**Arquivos:** `services/knowledge.py`, `services/db_knowledge_store.py`, `tasks/ingestion.py`,
`adapters/local_storage.py`, `adapters/text_extraction.py`, `db/repositories.py`

Task `ingest_document(document_id)`, pipeline da §5.4.1: `processing` → extração → chunking →
embedding em lotes de 32 → gravação transacional → `ready`.

- [x] Extração: `.txt`/`.md` direto, `.pdf` via `pypdf`, `.docx` via `python-docx`. Tipo não
  suportado → `failed` com mensagem explícita, no cadastro e não na task. A escolha do extrator
  é pela **extensão**, não pelo `Content-Type`: o header é o que o cliente resolveu mandar — um
  `.docx` chega rotineiramente como `application/octet-stream` — enquanto a extensão é o que o
  operador pode corrigir.
- [x] Chunking com `RecursiveCharacterTextSplitter`, separadores `["\n\n", "\n", ". ", " ", ""]`.
- [x] `DocumentRepository` resolve a tabela a partir de `embedding_dim`, via `CHUNK_ROWS`. A
  chave nunca vem de entrada do usuário (§5.4.2): vem de uma coluna com `CHECK`.
- [x] Falha em qualquer etapa → `failed` com o erro na coluna. Reprocessar é reenviar.
- [x] **Fila:** a mesma de `execute_run`, como a recomendação dizia, com
  `ingestion_soft_time_limit` (1800 s) próprio declarado em `task_annotations`.

**Desvio deliberado da §5.4.1: o chunking é em caracteres, não em tokens.** A spec pede 512
tokens com 64 de sobreposição. O modelo local **trunca a entrada em 512 tokens, em silêncio** —
a cauda de um chunk grande demais nunca chega ao vetor, enquanto o texto inteiro continua
armazenado e continua sendo devolvido pela busca, de modo que a passagem é recuperada por um
significado calculado só da sua primeira metade. Cortar exatamente no teto não deixa margem
para um tokenizador que discorde da estimativa. Ficou `CHUNK_CHARS = 1000` e `OVERLAP_CHARS =
120` (~12%, a proporção da spec), a uma razão pessimista de ~2 caracteres por token. Em
consequência, `chunks.token_count` guarda uma **estimativa** (`CHARS_PER_TOKEN = 3`) e está
nomeado como tal: nada cobra nem ramifica nela, e contar de verdade acoplaria o chunker ao
tokenizador de um modelo que a base pode trocar.

**O `soft_time_limit` não pôde ser argumento do decorador.** Argumentos são avaliados no
*import*, e este projeto só resolve `Settings` quando algo é construído — um módulo de task que
lesse `Settings` no import deixaria de ser importável numa máquina sem `DATABASE_URL`, que é
toda máquina de teste. Foi para `task_annotations` em `celery_app._config`, com o nome da task
por string, exatamente como a entrada do beat já faz para evitar o ciclo de import.

**A cláusula do soft time limit veio com a lição da Fase 2.** `SoftTimeLimitExceeded` deriva de
`Exception`, então sem uma cláusula nomeada *antes* do `except Exception` o documento gravaria o
nome do tipo em vez de `soft_time_limit_exceeded` — foi exatamente o defeito que a Fase 2 teve
de corrigir no executor de runs. O tipo entra injetado, porque `services` não importa Celery.

**Sem `autoretry_for`.** `tasks.runs` tem um porque um run que falhou antes do claim continua
`pending` e a redelivery é uma primeira execução legítima. Aqui o claim vem primeiro e toda
falha depois dele é gravada no documento, então um retry acharia `processing`, seria recusado
pelo claim e só ocuparia worker.

**Ficou para a Task 11:** os limites de 20 MiB por arquivo e 200 documentos por base. Eles são
recusas do *upload*, e a rota que os aplica é da Task 11 — adicioná-los agora seria configuração
que nada lê.

## Task 10: Busca semântica e o passo `retrieval` (F3.4) — **feito**

**Arquivos:** `domain/models.py`, `services/knowledge.py`, `services/db_knowledge_search.py`,
`graph/knowledge_tool.py`, `graph/builder.py`, `adapters/langgraph_runtime.py`,
`db/repositories.py`, `api/routes/agents.py`, `api/schemas.py`, `tasks/runs.py`

- [x] **Passo 1: A restrição de dimensão única por agente**

Todas as bases anexadas a um agente usam o mesmo modelo de embedding, validado **na associação**
(§4.5). Sem isso, uma busca multi-base ordena por distâncias de cosseno que não são grandezas
comparáveis — e produz ranking arbitrário com aparência de correção. É a validação mais
importante da tarefa e a menos evidente.

Implementada como `domain.models.one_embedding(bases)`, consultada em **dois** lugares: na
associação (`POST /agents`, 422 com os nomes das bases e seus modelos) e de novo dentro da
busca. A repetição é deliberada — a associação é onde se *pega* o erro, a busca é onde ele
faria estrago, e linhas podem ser editadas por algo que não seja o formulário que validou.
Compara por provedor **e** modelo: um modelo hospedado e um local podem ter o mesmo nome e não
compartilham espaço vetorial.

- [x] **Passo 2: A ferramenta sintética**

`search_knowledge_base(query)`, construída pelo runtime a partir das bases anexadas e **não
persistida** em `tools` (§4.2). Exposta só quando há base anexada. A `description` enumera as
bases e suas descrições — é o texto que decide se o modelo busca.

`Agent` ganha `knowledge_bases: list[KnowledgeBaseRef]`, e `to_agent` passa a carregá-las. Query
da §5.4.2 literalmente: `k = 5`, score mínimo `0.3`, e o `filename` no resultado — sem a origem o
agente não pode citar a fonte.

Ficou em `graph/knowledge_tool.py`, ao lado de `graph/tools.py` e não dentro dele: aquele
módulo traduz o JSON Schema de uma ferramenta *cadastrada* e roteia para um dispatcher; este
tem schema fixo e um destino só. `search_knowledge_base` virou também um **nome reservado** em
`RESERVED_TOOL_NAMES` — uma ferramenta cadastrada com esse nome seria vinculada ao lado da
sintética, duas ferramentas com um nome, e a chamada resolveria para a que a biblioteca
alcançasse primeiro.

- [x] **Passo 3: O passo `retrieval` na timeline**

Aqui está o desenho que a spec não resolve. Uma ferramenta sintética volta como `ToolMessage` como
qualquer outra, e vira `TOOL_RESULT` — mas a §4.6 quer um passo `retrieval` com
`{query, hits: [{document, score, excerpt}]}`.

O `ToolMessage` carrega `tool_call_id`, **não** o nome da ferramenta. A tradução precisa lembrar o
par id→nome do `AIMessage` anterior, que `_translate_ai` já percorre. Quando o resultado casa com
o nome da ferramenta de busca, emite `RETRIEVAL` com o JSON já parseado em vez de `TOOL_RESULT`.

**O `TOOL_CALL` continua sendo emitido**, e isso é deliberado: `usage` viaja no primeiro evento que
a mensagem produz (ver o comentário em `_translate_ai`), e suprimir o `tool_call` da busca perderia
os tokens daquela iteração. A `query` é ecoada pela própria ferramenta no JSON de resultado.

**Uma distinção que o plano não previa: busca que falhou ≠ busca sem resultado.** Só um resultado
*bem-sucedido* vira `RETRIEVAL`; uma falha continua `TOOL_RESULT` com `is_error`. Um `retrieval`
vazio diz "os documentos não cobrem a pergunta"; se o provedor de embedding recusou, é outra
coisa, e o operador leria a primeira como um fato sobre os seus documentos.

**Um defeito que o teste pegou:** a ferramenta sintética deixava exceção escapar para dentro do
grafo. `graph/tools.py` promete ao modelo texto legível em vez de exceção para toda ferramenta
cadastrada; a sintética não cumpria essa promessa, e um provedor de embedding recusando uma
requisição derrubaria a execução inteira — com o erro da execução nomeando o provedor, não a
busca. Agora ela devolve `ERROR_PREFIX + motivo`, o mesmo formato de fio que o runtime já
decodifica como `is_error`.

## Task 11: Rotas de conhecimento — **feito**

**Arquivos:** `api/routes/knowledge.py`, `api/schemas.py`, `api/main.py`, `config.py`,
`db/repositories.py`, `.env.example`

- [x] `GET`/`POST` `/knowledge-bases`, `POST /knowledge-bases/{id}/documents` (multipart,
  enfileira a ingestão), `GET /knowledge-bases/{id}/search` (depuração).
- [x] Os limites da §7.3.4 que a Task 9 adiou: `DOCUMENT_MAX_BYTES` (20 MiB) e
  `DOCUMENTS_PER_BASE` (200), aplicados por esta rota, que é quem recusa o upload.

**Troca de modelo de embedding é destrutiva** (§4.5): invalida todos os vetores e exige
reprocessamento. Tratar como tal — não é um `PATCH` comum. **Resolvido não oferecendo rota
nenhuma de edição.** Base cadastrada no modelo errado se apaga e se cria de novo, que é a mesma
quantidade de reprocessamento dita honestamente. Um `PATCH` que aceitasse os outros campos
convidaria a pergunta "e por que não este?" toda vez.

**Três rotas além do que o plano listou**, cada uma porque a alternativa era um beco:

- `GET /knowledge-bases/{id}/documents` — a tela da Task 12 precisa do status por documento;
  sem ela não há o que renderizar.
- `DELETE /knowledge-bases/{id}/documents/{id}` — "reprocessar é reenviar" (§5.4.1) enche a
  base de falhas que alguém já corrigiu, e nada as tirava.
- `DELETE /knowledge-bases/{id}` — é a **única** forma de corrigir uma base cadastrada no modelo
  de embedding errado, dado que não há edição. Recusa com 409 quando um agente a segura
  (`RESTRICT`), como `DELETE /tools/{id}` já faz.

**Uma dependência que faltava e derrubaria tudo:** `python-multipart`. O FastAPI a exige no
*import* para declarar um parâmetro `UploadFile`, não no request — sem ela a aplicação inteira
falha ao subir, inclusive o `/health`, que é o endpoint que existe para dizer o que quebrou.

**O teto de tamanho é honesto sobre o que é.** Lê em pedaços com total corrente, então um
arquivo muito acima do teto custa um pedaço de memória em vez de todo ele — mas quando o
handler roda, o Starlette já recebeu o corpo multipart inteiro. É um teto sobre o que o
processo segura e o worker será mandado embutir, não sobre o que o socket aceita.

## Task 12: Upload através do proxy do web, e a tela (F3.6) — **feito**

**Arquivos:** `apps/web/src/app/api/[...proxy]/route.ts` (+ teste), `src/lib/api.ts`,
`src/lib/knowledge.ts` (+ teste), `src/app/knowledge-bases/`, `src/app/layout.tsx`

- [x] **Passo 1: Consertar o proxy — sem isso o upload não funciona**

`await request.text()` sobre bytes de PDF os corrompe: decodifica como UTF-8, e todo byte fora
do ASCII vira U+FFFD. O upload responde 202, a ingestão roda, e a base enche de chunks de
caractere de substituição — nada reporta. Agora **todo** corpo vai como `arrayBuffer()`, um
caminho só para JSON e arquivo, em vez de um ramo que adivinha qual é qual por um cabeçalho que
o cliente escolheu.

**Meia correção do plano:** o `content-type` **já** era repassado verbatim — o fixo era só o
*fallback* para requisição sem cabeçalho nenhum. O teste do boundary passou antes da correção, e
está mantido porque a garantia continua valendo.

**A decisão sobre o teto de corpo do Next:** o padrão menor que o plano temia é o
`serverActions.bodySizeLimit` (1 MB), e ele **não se aplica** — o upload é `fetch` de um
componente cliente para o route handler, não Server Action. Route handler auto-hospedado não tem
teto próprio. Nada a configurar; registrado para não ser re-investigado.

- [x] **Passo 2: A tela** — lista, upload, status de ingestão por documento
  (`pending`/`processing`/`ready`/`failed` com o erro visível) e a busca de depuração.

**"Upload com progresso" virou estado, não barra.** `fetch` não expõe progresso de upload; só
`XMLHttpRequest` expõe. Trocar o cliente inteiro por XHR para uma barra de 20 MiB não se paga —
a tela mostra `Uploading <arquivo>…` e depois o documento na lista com o seu status.

**O que a tela pesquisa a cada 2 s enquanto algo não assentou.** A ingestão é a única coisa
deste produto que acontece *depois* que a requisição que a começou retorna; uma tela que
mostrasse `pending` e nunca mudasse seria indistinguível de um worker quebrado. Para de
pesquisar assim que tudo assenta — a lista não é ao vivo, está se pondo em dia.

**O formulário não oferece o modelo de embedding.** É a escolha irreversível por base (§4.5), e
um select num formulário de criação é onde uma escolha irreversível é feita com menos cuidado.
Usa o padrão do deployment; o modelo de cada base aparece na lista ao lado dela, com o aviso.
**Consequência assumida:** a coexistência local + hospedado que a D10 permite não é alcançável
pela interface nesta fase — só trocando `DEFAULT_EMBEDDING_MODEL`.

O status por documento é o que torna a ingestão observável: sem ele, um PDF que falhou na extração
é indistinguível de um que ainda está processando, e a base responde busca vazia sem explicação.

---

# Bloco D — Memória (F3.5)

## Task 13: `update_agent_memory` — **feito**

**Arquivos:** `domain/models.py`, `services/memory.py`, `services/db_memory_store.py`,
`adapters/memory_builder.py`, `adapters/usage.py`, `adapters/chat_models.py`,
`tasks/memory.py`, `tasks/runs.py`, `alembic/versions/0004_agent_memory.py`,
`db/models.py`, `db/repositories.py`, `api/routes/agents.py`, `api/schemas.py`

Colunas de `agents` que a §4.3 pede e não existem: `memory_enabled`, `memory_summary`,
`memory_summary_runs`, `memory_updated_at`.

| Aspecto | Regra |
| --- | --- |
| Modelo | `cheap_model` do provedor **do agente** (Task 4) — compressão, não raciocínio |
| Elegibilidade | Apenas `succeeded`. Registrar falhas ruidosas degrada as execuções seguintes |
| Tamanho | Teto de 2000 caracteres, instruído no prompt **e** truncado na gravação |
| Concorrência | `UPDATE ... WHERE memory_summary_runs = :expected`; em conflito, reenfileira |
| Custo | Somado a `runs.cost_cents` da execução de origem (Task 5 tornou isso possível) |
| Falha | Não fatal. Duas tentativas; esgotadas, preserva o sumário anterior e loga `WARNING` |
| Reinicialização | `PATCH /agents/{id}` com `memory_summary: null` |

**Fora do caminho crítico (I4).** Enfileirada em `tasks/runs.py` ao lado de
`enqueue_completion_triggers`, depois do estado terminal escrito — mesmo lugar e mesmo motivo. A
execução já acabou; a memória falhar não pode reabri-la.

**O prompt pede fatos, não narrativa.** Fatos estáveis do domínio, preferências observadas, falhas
anteriores com sua resolução. Narrativa cronológica envelhece mal e consome o orçamento de
caracteres — está na §5.3 e precisa estar no prompt.

**Montagem do system prompt (§4.3.1) muda.** `Agent.system_prompt()` hoje concatena objetivo e
guidance. Passa a ser: objetivo, guidance, descrição das bases (estáveis, ponto de cache), depois
`memory_summary` e contexto do gatilho (variáveis por execução). A ordem é definida pelo cache de
prompt e inverter custa o prefixo cacheado em toda execução.

- [x] Colunas + migração `0004`, portão `M` (subiu, desceu, subiu de novo contra o Postgres do
  compose).
- [x] `MemoryBuilder` e `MemoryStore` como portas; `ChatMemoryBuilder` no `cheap_model` do
  provedor **do agente**; task com duas tentativas; custo somado à execução de origem.
- [x] Reinicialização por `PATCH /agents/{id}` com `memory_summary: null` — que também zera
  `memory_summary_runs` e `memory_updated_at`, senão a linha reporta um sumário de sete
  execuções onde não há nenhum.

**Um defeito que a suíte pegou, e não pelo teste que eu escrevi.** Publiquei a memória *antes*
do encadeamento em `execute_run`. Um publish que levanta derruba a task, então o que é publicado
em segundo lugar não é publicado de jeito nenhum quando o primeiro falha — e os dois não valem o
mesmo: encadeamento começa o trabalho de outro agente, memória é uma anotação sobre trabalho já
terminado. Invertido, um soluço do broker numa task que ninguém espera custaria silenciosamente
uma execução encadeada que alguém espera. Ordem agora: encadeamento, depois memória, com o
motivo escrito no código e um teste sobre a ordem.

**O sintoma foi outro, e vale registrar.** Os testes de `tasks/runs.py` dublavam
`enqueue_completion_triggers` e não o novo publish — então a suíte unitária alcançou um Redis
que não existe, tentou reconectar 20 vezes e passou de 27 s para 4 min **continuando verde**.
Uma suíte lenta é o sintoma barato; a versão cara é o mesmo publish real num teste que não
percebe.

**O switch desliga a leitura, não só a escrita.** `memory_enabled=False` tira o sumário do
prompt em `system_prompt()`. Só parar de escrever deixaria o último sumário na frente do modelo
para sempre, com a chave reportando que a memória está desligada.

**Fica para a Fase 4:** a memória não aparece na interface. `AgentOut` a publica e o `PATCH` a
reinicializa, mas a tela do agente ainda não a mostra — é conteúdo de prompt que o operador
nunca escreveu, e não vê-lo é o que torna um agente que aprendeu algo errado inexplicável.

---

## Task 14: Verificação da fase — **feita**, registrada em `docs/2026-08-14-fase-3-verificacao.md`

Dois defeitos expostos e corrigidos (`source_step` apontando para a chamada; a API sem permissão
de escrita no próprio volume), mais um terceiro registrado e não corrigido (`gemini-3.5-pro` no
catálogo respondendo 404 para esta chave). O roteiro rodou em `gemini-3.5-flash-lite`: a cota
diária do `flash` já estava esgotada quando a verificação começou.

1. Suíte unitária verde, sem tocar em provedor nem em rede
2. Suíte de integração com Postgres e Redis de pé
3. `alembic upgrade head` e `downgrade -1` nas migrações novas
4. `ruff check`, `ruff format --check`, `tsc --noEmit`, `eslint`, `next build`
5. **Ponta a ponta, que é o que prova a fase:**
   - cadastrar `transform`, testá-la pela rota de teste com `data` inline, depois num agente real
     com `source_step` apontando para o resultado de uma chamada HTTP anterior — e confirmar que
     os dados **não** voltaram ao contexto;
   - subir dois documentos numa base `fastembed`, ver o status ir a `ready`, buscar pela tela de
     depuração, e então ver o agente chamar `search_knowledge_base` sozinho com o passo
     `retrieval` renderizado com scores e nome do documento;
   - rodar o mesmo agente duas vezes e confirmar que a segunda execução carrega o sumário da
     primeira;
   - conferir `cost_cents` preenchido, incluindo o custo do sumarizador atribuído à execução de
     origem;
   - `/runs` com mais de 50 execuções, e a paginação alcançando as antigas.
6. Registrar o resultado em `docs/2026-08-13-fase-3-verificacao.md`, como as fases anteriores

---

## Riscos

| Risco | Mitigação |
| --- | --- |
| Prefixos E5 omitidos degradam a busca em silêncio | Dois métodos no protocolo `Embedder`, teste nos dois sentidos (Task 8) |
| Sessão compartilhada entre ferramentas paralelas | Fábrica de sessão por chamada, decidido em D2 e escrito no módulo |
| Timeout de expressão que não interrompe nada | Assumido explicitamente em D3, com teto de entrada como defesa real |
| `onnxruntime` no processo da API | Import dentro da função, como `ProviderSpec.build` já faz |
| Primeira ingestão travando por download de modelo | Modelo baixado na build da imagem (Task 8, passo 3) |
| Ingestão pesada bloqueando execuções agendadas | Soft time limit próprio; fila separada fica registrada como saída se aparecer |
| Bases com modelos diferentes no mesmo agente | Validado na associação — ranking arbitrário com aparência de correção é o pior modo de falha desta fase |
| Catálogo de modelos envelhecendo | `GET /providers` publica; formulário vira select; acrescentar é uma linha |
| Escopo de 14 tarefas | Linha de corte após a Task 6: `transform` + custo + paginação já é demonstrável |
