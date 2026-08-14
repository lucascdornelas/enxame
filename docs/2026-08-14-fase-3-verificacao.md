# enxame — Fase 3 (Conhecimento, memória e `transform`): verificação

**Data:** 14/08/2026. Registro do que foi construído, do que foi verificado ao vivo, e dos
defeitos que a verificação expôs.

Planos executados: `superpowers/plans/2026-08-13-enxame-fase-3-conhecimento.md` (conteúdo) e
`superpowers/plans/2026-08-13-enxame-fase-3-execucao.md` (protocolo). Entregas F3.1 a F3.8 da
§8.1 da spec.

---

## O que entrou

| Entrega | Onde |
| --- | --- |
| F3.1 — tabelas de conhecimento, uma `chunks_<dim>` por dimensão, índices HNSW | `alembic/versions/0003_knowledge.py`, `db/models.py` |
| F3.2 — pipeline de ingestão | `services/knowledge.py`, `services/db_knowledge_store.py`, `tasks/ingestion.py`, `adapters/text_extraction.py`, `adapters/local_storage.py` |
| F3.3 — `Embedder` com `fastembed` e OpenAI | `domain/protocols.py`, `adapters/embedders.py` |
| F3.4 — `search_knowledge_base` e o passo `retrieval` | `graph/knowledge_tool.py`, `services/db_knowledge_search.py`, `adapters/langgraph_runtime.py` |
| F3.5 — `update_agent_memory` com sumário incremental | `services/memory.py`, `adapters/memory_builder.py`, `tasks/memory.py`, migração `0004` |
| F3.6 — tela `/knowledge-bases` com busca de depuração | `apps/web/src/app/knowledge-bases/`, `src/lib/knowledge.ts` |
| F3.7 — ferramenta `transform` | `domain/models.py`, `adapters/transform_tool.py`, `services/db_step_reader.py` |
| F3.8 — formulário sensível ao `kind` | `apps/web/src/app/tools/tool-form.tsx`, `src/lib/forms.ts` |

Além do escopo da fase, por decisão registrada no plano de execução: custo por execução
(`domain/pricing.py`), catálogo de modelos por provedor, paginação com cursor em `/runs`, e
`run_id` propagado até os executores de ferramenta — os itens 3, 6 e 8 do doc de melhorias.

## Decisões que a execução fechou

| # | Decisão | Onde está escrita |
| --- | --- | --- |
| D1 | Chunking em **caracteres** (1000/120), não em tokens | `services/knowledge.py` |
| D2 | Ingestão na **mesma fila** de `execute_run`, com soft time limit próprio de 1800 s | `tasks/celery_app.py` |
| D3 | Sessão por chamada nos stores de conhecimento e memória | `services/db_*.py` |
| D4 | Sem rota de edição de base — trocar o modelo é apagar e recriar | `api/routes/knowledge.py` |
| D5 | O formulário não oferece o modelo de embedding; usa o padrão do deployment | `apps/web/.../base-form.tsx` |
| D6 | Encadeamento é publicado **antes** da memória | `tasks/runs.py` |

**Desvio deliberado da §5.4.1: chunking em caracteres.** A spec pede 512 tokens com 64 de
sobreposição. O modelo local trunca a entrada em 512 tokens **em silêncio** — a cauda de um
chunk grande demais nunca chega ao vetor, enquanto o texto inteiro continua armazenado e
continua sendo devolvido pela busca. Ficou 1000 caracteres com 120 de sobreposição, a uma razão
pessimista de ~2 caracteres por token, e `chunks.token_count` guarda uma estimativa nomeada
como tal.

**Desvio deliberado da §4.5: o modelo local não é o `intfloat/multilingual-e5-small`.** O
fastembed não o oferece; a entrada E5 dele é `multilingual-e5-large`, com 1024 dimensões e
2,2 GB. Ficou `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, que preserva as
duas propriedades que a spec argumentou — 384 dimensões e multilíngue — em 0,22 GB.

---

## Verificação

**Suítes.** 740 testes unitários, 114 de integração, 151 no frontend. `ruff check`,
`ruff format --check`, `tsc --noEmit`, `eslint` e `next build` limpos.

**Migrações.** `0003` e `0004` subiram e desceram contra o Postgres do compose. A `0004` subiu,
desceu (as quatro colunas de memória somem de `agents`) e subiu de novo.

**Disciplina de cota, antes de começar.** Os 235 gatilhos habilitados sobrando das fases
anteriores — 38 cron e 85 de encadeamento — foram desligados antes da primeira execução. Foi a
lição da Fase 2, aplicada: lá, um cron de um em um minuto somado ao encadeamento consumiu a
cota do dia em minutos.

**Ponta a ponta, com a pilha de pé e contra o Gemini real:**

- `transform` pela rota de teste com `data` inline → resultado correto; com `source_step` fora
  de execução → recusa nomeando a alternativa; com os dois argumentos → recusa explicando por
  quê;
- `transform` com `source_step` dentro de uma execução real → **defeito 1 abaixo**, corrigido, e
  reverificado: o modelo corrige o ordinal na primeira tentativa e a chamada carrega
  `{'source_step': 2}` — o array de 24 leituras **não** é reemitido pelo modelo, que é o que a
  ferramenta existe para evitar;
- upload de dois `.md` → **defeito 2 abaixo**, corrigido, e reverificado: `pending` → `ready`,
  um chunk cada, arquivos gravados sob nome gerado (`43f6d79e-….md`), nunca o nome enviado;
- busca de depuração → `worker.md` a 0,690 para "como reinicio o worker?" e **zero hits** para
  "qual e a capital da Australia?" — o piso de 0,3 fazendo o que existe para fazer;
- agente com a base anexada → chamou `search_knowledge_base` sozinho, o passo apareceu como
  `retrieval` com `query`, `document`, `score` e `excerpt`, e a resposta citou `worker.md`;
- **PDF pelo proxy do web (porta 3000)** → SHA-256 do arquivo local **idêntico** ao gravado no
  volume, 642 bytes, extraído e devolvido pela busca a 0,900. É a prova da correção da Task 12a:
  antes dela os 4 bytes acima de 127 teriam virado U+FFFD e o arquivo chegaria corrompido com
  resposta 202;
- **memória entre execuções** → a execução 1 gravou `- User: Lucas.\n- Preferences: Short
  answers, Portuguese language.` (fatos, não narrativa, como o prompt pede); a execução 2
  perguntou "qual é o meu nome e como prefiro as respostas?" e respondeu **"Seu nome é Lucas e
  você prefere respostas curtas, em português"** — sem buscar nada, porque esse fato não está em
  documento nenhum: veio do sumário no system prompt;
- **custo do sumarizador na execução de origem** → a execução 1 gastou 0,0572 ¢ sozinha e a
  linha guarda 0,0924 ¢; a diferença de 0,0352 ¢ é a chamada do sumarizador, atribuída como a
  §5.3 manda;
- reinicialização por `PATCH /agents/{id}` com `memory_summary: null` → sumário, contador e
  timestamp zerados juntos;
- paginação → 982 execuções percorridas em 20 páginas de 50, terminando com `next_cursor` nulo.

---

## Defeitos que a verificação expôs

### 1. `source_step` apontando para a chamada em vez do resultado

O agente chamou `forecast_summary` com `source_step: 1`. O passo 1 é o **tool_call**; o
resultado é o passo 2. O payload de uma chamada não tem `content`, então a expressão recebeu a
papelada da própria chamada e falhou com `In function max(), invalid type for value: None` — um
erro de tipo do JMESPath que não diz nada sobre ter apontado um passo cedo demais.

O modelo não desistiu: **refez a busca HTTP e tentou de novo, três vezes**, cada uma pagando a
chamada externa, e no fim respondeu a partir do JSON cru que estava no contexto — exatamente o
que `source_step` existe para evitar. A execução terminou como `succeeded`.

**Corrigido** em `_origin_from`: um passo de chamada é recusado nomeando o próximo ordinal
(`Step 1 is the *call* to get_forecast, not its result. A call and its result are two steps:
try 2.`). Reverificado ao vivo: o modelo errou o ordinal de novo, leu a mensagem e acertou na
tentativa seguinte — **7 iterações → 4, custo 0,3909 ¢ → 0,1432 ¢**.

A descrição do argumento também mudou (`"the tool_result step … the step *after* the call"`),
mas foi a mensagem de erro que resolveu, não a descrição: o modelo errou o ordinal mesmo com a
descrição corrigida.

### 2. A API não conseguia escrever no próprio volume

`PermissionError: [Errno 13] Permission denied: '/data/files/….md'`. O `Dockerfile` cria o
usuário `enxame` (uid 10001), mas nada criava `/data/files` **na imagem** — e o Docker semeia um
volume nomeado a partir do diretório da imagem, permissões inclusive. Sem nada naquele caminho,
ele cria um diretório de `root`, e o processo não privilegiado não grava um documento sequer.

**Nenhum teste alcançaria isso.** Os de integração escrevem num `tmp_path` que o usuário do teste
já possui; a falha exige a imagem real, o volume real e o usuário real ao mesmo tempo. Chegou
como 500 num upload que já tinha sido validado e aceito.

**Corrigido** com `RUN mkdir -p /data/files && chown -R enxame:enxame /data` antes do `USER`, e
`ENV KNOWLEDGE_STORAGE_ROOT=/data/files` na imagem para que o caminho e a permissão não possam
divergir. O volume existente foi recriado — estava vazio, que era o defeito.

### 3. Dois enganos meus que são falhas de documentação do produto

Registrados porque a primeira pessoa a usar `transform` vai tropeçar nos mesmos:

- **a expressão é avaliada contra `{"data": …}`** e precisa começar em `data.`. Escrita sem o
  prefixo ela **compila** — todo nome é legal em JMESPath — e só falha contra dados reais, com
  um erro que nomeia uma função e não o engano. Nada na API dizia isso; o exemplo da interface
  já trazia o prefixo, mas quem cadastra pela API não vê exemplo nenhum. Agora está na
  descrição do campo `expression` e no docstring de `TransformToolConfig`;
- o mesmo vale para `source_step`, no defeito 1.

---

## O que a verificação mostrou sobre cota

**A cota diária do `gemini-3.5-flash` já estava esgotada quando a verificação começou** — 20
requisições por dia por modelo no free tier, gastas antes, com a primeira execução falhando em
`RESOURCE_EXHAUSTED` e `iterations: 0`. O roteiro inteiro rodou em `gemini-3.5-flash-lite`, que
tem cota própria por modelo.

Duas observações que valem mais que o contratempo:

1. **A cota é por modelo.** Trocar o modelo do agente é a saída imediata quando um esgota, e o
   catálogo da Task 4 torna isso um select em vez de um palpite. Está escrito no runbook que
   subiu como documento de teste.
2. **`gemini-3.5-pro` responde 404 para esta chave.** Ele está no catálogo que o `/providers`
   publica e que o formulário oferece — é exatamente o mesmo que a Fase 2 registrou sobre o
   `gemini-2.5-pro`. Um modelo listado que 404 é oferecido a quem não pode usá-lo, e a falha só
   aparece na primeira execução. **Não corrigido nesta fase**; entra abaixo.

**Ressalva do roteiro:** com tudo no `flash-lite`, o agente e o sumarizador de memória rodaram
no mesmo modelo. A diferença entre "modelo do agente" e "modelo econômico do provedor" — o
`cheap_model` da Task 4 — não foi exercitada ao vivo, só em teste.

---

## Próximo, em ordem de urgência

1. **`gemini-3.5-pro` no catálogo respondendo 404.** Mesma classe do defeito que a Fase 2
   registrou. Ou o catálogo passa a refletir o que a chave alcança, ou o formulário avisa. É a
   segunda vez que essa forma de erro aparece.
2. **A memória não aparece na interface.** `AgentOut` a publica e o `PATCH` a reinicializa, mas a
   tela do agente não a mostra. É conteúdo de prompt que o operador nunca escreveu — não vê-lo é
   o que torna um agente que aprendeu algo errado inexplicável.
3. **Escolha do modelo de embedding por base pela interface.** A D10 permite base local e
   hospedada convivendo; o formulário não oferece a escolha, então na prática só existe o padrão
   do deployment.
4. **Documento preso em `processing`.** Um worker morto no meio da ingestão deixa o documento
   nesse estado para sempre — nenhuma redelivery o reclama, porque o claim só aceita `pending`.
   As execuções ganharam varredura na Fase 2; os documentos não têm nenhuma. A recuperação é
   reenviar o arquivo, e nada na tela diz isso.
5. **Teto de custo mensal (F4.2).** Continua sendo a única coisa que falta para o gasto ter um
   limite que não dependa de alguém olhar.
