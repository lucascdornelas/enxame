# enxame — Fase 2: Gatilhos — Plano de Implementação

> **Para trabalhadores agênticos:** SUB-SKILL OBRIGATÓRIA: use superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans para implementar este plano tarefa a tarefa. Os passos usam sintaxe de checkbox (`- [ ]`) para rastreamento.

**Objetivo:** um agente deixa de depender de alguém clicar. Pela interface se cadastra um gatilho **cron** (agenda) ou **webhook** (serviço externo faz `POST`), e a execução acontece sozinha, com o mesmo histórico, timeline e custo que a execução manual já produz.

**Referência:** `docs/superpowers/specs/2026-08-09-enxame-design.md` (v2.1), §3.6, §4.4, §6.3. Entregas **F2.1, F2.2, F2.3, F2.5 e F2.6** da §8.1.

**Três tipos de gatilho entram:** `cron` (agenda), `webhook` (serviço externo) e `agent_completion` (a conclusão de um agente dispara outro — F2.4, §5.2.1). O `manual` já existe desde a Fase 1.

**Escopo — o que NÃO entra:** bases de conhecimento (Fase 3), custo e governança (Fase 4) e subagentes (Fase 5). O teto de custo mensal, que a spec cita como barreira final contra ciclos de encadeamento, é da Fase 4 — então nesta fase a barreira é só o `MAX_CHAIN_DEPTH`, e isso precisa estar escrito em algum lugar que o operador leia.

---

## O que a Fase 1 deixou pronto, e no que isso muda o trabalho

Ler antes de começar. Três decisões da Fase 1 mudam como um gatilho deve ser escrito:

1. **Quem começa uma execução é o worker, não quem dispara.** `RunRepository.claim(run_id)` é um `UPDATE ... WHERE id = :id AND status = 'pending'` cujo número de linhas afetadas decide qual entrega é dona da execução. Um gatilho **cria a linha em `pending` e enfileira** — exatamente como `POST /agents/{id}/run` faz. Nenhum caminho novo de execução deve ser inventado.
2. **`execute_run.delay(...)` pode falhar depois do commit.** A rota manual resolveu com `RunRepository.abandon(run_id, RUN_NOT_QUEUED)`, um UPDATE condicional que só casa se a execução ainda estiver `pending` — e, se não casar, responde 202 porque a publicação chegou. Todo disparo de gatilho tem o mesmo problema e deve reusar o mesmo mecanismo, não recriá-lo.
3. **`delay` bloqueia o event loop.** É publicação síncrona e o `task_publish_retry` dorme entre tentativas. No caminho HTTP isso já vai por `run_in_threadpool`; dentro da task `tick`, que é síncrona, o problema não existe.

E uma dívida que esta fase **paga**: desde a Task 16 da Fase 1, uma execução deixada em `running` por um worker morto é recusada por toda reentrega, para sempre, porque `claim` só aceita `pending`. Nada escreve `RunStatus.CANCELLED`. A varredura da §3.6b é essa varredura — ela é parte da Task 2 aqui, e não é acessório.

---

## Três decisões que a spec não fecha

Resolver antes de implementar; cada uma muda código.

### D1 — De onde vem a chave de idempotência de um webhook

A spec define o índice `UNIQUE (trigger_id, idempotency_key) WHERE idempotency_key IS NOT NULL` e diz que "webhook reenviado retorna a execução existente com 200". Não diz **quem produz a chave**.

| Opção | A favor | Contra |
| --- | --- | --- |
| Cabeçalho `Idempotency-Key` | Convenção estabelecida; o emissor controla; não exige configuração | Muito emissor não manda nada, e aí não há idempotência nenhuma |
| Campo do payload, configurado no gatilho (`{{ payload.order_id }}`) | Funciona com qualquer emissor; a chave é o identificador do negócio | Mais um campo no cadastro; ausente em runtime vira decisão |
| Hash do corpo | Nunca ausente | Reenvio legítimo com o mesmo corpo é engolido; um retry após falha some |

**Recomendação:** cabeçalho quando presente, senão o campo configurado, senão nenhuma (a execução ocorre). Cobrir a precedência com teste — é a regra que ninguém vai lembrar em seis meses.

### D2 — Limite de tamanho do corpo do webhook

A spec não define nenhum. O corpo entra no `input_template`, o resultado entra no contexto do modelo e **é pago por token**. Um `POST` de 10 MB num endpoint sem autenticação de usuário é ataque de custo e de janela de contexto ao mesmo tempo.

Já existe precedente na casa: `TOOL_MAX_RESPONSE_BYTES` corta a resposta de ferramenta **enquanto os bytes chegam**, não depois de bufferizar. O ingress de webhook merece o mesmo tratamento e a mesma disciplina. **Recomendação:** `WEBHOOK_MAX_BODY_BYTES`, default 256 KB, aplicado no ingress; acima disso, 413.

### D3 — O token no caminho da URL

`POST /hooks/{token}` põe a credencial na URL, que vaza por log de acesso, proxy reverso, histórico e `Referer`. A spec decidiu assim e a decisão fica — é o que emissor de webhook sabe fazer sem configuração. O plano precisa das mitigações: **nunca registrar o caminho de `/hooks/*` em log**, e uma rota de **regeneração de token**, porque um segredo que não pode ser trocado não é um segredo depois do primeiro vazamento.

---

## Task 1: Domínio e schema de gatilhos

**Arquivos:** `domain/models.py`, `db/models.py`, `alembic/versions/0002_triggers.py`

- [ ] **Passo 1: Testes de domínio primeiro**

O `Trigger` do domínio é onde as restrições condicionais por tipo viram mensagem legível. Testar, no mínimo:

- `cron` sem `cron_expression` é recusado; com expressão inválida também
- `cron` sem `timezone`, ou com timezone que não existe na IANA, é recusado
- `webhook` nasce com token; o token **não** é aceito do usuário
- um `input_template` é obrigatório em ambos
- `agent_completion` exige `source_agent_id`; sem ele é recusado. `on_status` tem default
  `{succeeded}` e não pode ser lista vazia — um gatilho que nunca dispara é quase sempre
  um engano, e é mais barato recusar no cadastro do que investigar depois

- [ ] **Passo 2: Tabela e migração**

Seguir §4.4 literalmente. `source_agent_id` e `on_status` são usados pela Task 6; `next_run_at` e `last_run_at`, pela Task 2. As restrições condicionais são `CHECK` no banco **e** validação Pydantic na API: o banco é a garantia, a API é a mensagem.

Duas colunas novas em `runs`, que a Fase 1 não criou:

```sql
ALTER TABLE runs ADD COLUMN trigger_id UUID REFERENCES triggers(id) ON DELETE SET NULL;
ALTER TABLE runs ADD COLUMN idempotency_key TEXT;
CREATE UNIQUE INDEX idx_runs_idempotency ON runs (trigger_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
```

`ON DELETE SET NULL` e não `CASCADE`: apagar um gatilho não pode apagar o histórico do que ele já fez.

- [ ] **Passo 3: Verificar a migração nos dois sentidos**

`alembic upgrade head` e `alembic downgrade -1` contra o Postgres do compose. Uma migração que não desce não é reversível em produção, e é a primeira desta base a alterar tabela existente.

---

## Task 2: A task `tick` — agendamento e varredura

**Arquivos:** `services/scheduler.py`, `tasks/beat.py`, testes de unidade e integração

Esta é a task de maior risco do plano. O cálculo de horário tem três casos que só aparecem em produção, e a spec já os nomeia (§3.6).

- [ ] **Passo 1: Testes do cálculo, com relógio injetado**

Nada aqui pode chamar `datetime.now()` diretamente — o relógio é parâmetro, senão os casos abaixo não são testáveis.

| Caso | Comportamento exigido |
| --- | --- |
| Timezone | `America/Sao_Paulo` às 08:00 dispara às 08:00 locais, não em UTC |
| Atraso prolongado | Após 3 h fora do ar, um agendamento horário dispara **uma vez**, não três. `next_run_at` avança para a próxima ocorrência futura e o salto é registrado |
| Horário de verão — hora inexistente | Ignorada, sem disparo e sem travar o cálculo |
| Horário de verão — hora duplicada | Dispara **uma** vez |
| Sem deriva | `next_run_at` é recalculado a partir do **horário agendado**, nunca de `now()` |

O último é a diferença entre um agendamento de 08:00 continuar às 08:00 e ele escorregar alguns segundos por dia até virar 08:04 no fim do ano.

- [ ] **Passo 2: Seleção concorrente**

`SELECT ... WHERE type='cron' AND enabled AND next_run_at <= now() FOR UPDATE SKIP LOCKED`. Dois beats sobrepostos — um tick que passe de 60 s — não podem disparar o mesmo gatilho duas vezes. **Isto precisa de teste de integração com duas sessões concorrentes**, do mesmo jeito que o `claim` da Fase 1 precisou.

- [ ] **Passo 3: A varredura de órfãs**

Execuções em `running` há mais de `2 × RUN_SOFT_TIME_LIMIT` viram `failed` com motivo `worker_lost`. É a dívida da Task 16 sendo paga. Decidir e registrar: `failed` ou `cancelled`? A spec diz `failed` com motivo; `RunStatus.CANCELLED` continua sem escritor, e vale dizer isso em voz alta em vez de deixar o enum com um membro morto.

- [ ] **Passo 4: Uma entrada só no Beat**

`tick` a cada 60 s, e nada mais. Agendamentos são dados criados em runtime pela interface; o Beat lê schedule estático, e é por isso que ele não pode conhecê-los.

- [ ] **Passo 5: Commit**

```
feat: add the tick task for schedules and orphan runs
```

---

## Task 3: Resolução de `input_template`

**Arquivos:** `adapters/trigger_templating.py`

Chave **dupla** (`{{ payload.order_id }}`), deliberadamente diferente da chave simples (`{param}`) das ferramentas, para não colidir com JSON literal (§4.4). Não reusar o `templating.py` da Fase 1 sem ler os dois: a sintaxe difere de propósito.

- Caminho aninhado: `{{ payload.customer.name }}`
- **Placeholder ausente resolve para string vazia, com aviso registrado na execução.** Interromper por um campo opcional ausente é pior que prosseguir com contexto reduzido — mas o aviso precisa aparecer na timeline, senão o operador vê um agente respondendo sobre nada e não descobre por quê
- Um payload que não é objeto (array, escalar) não pode explodir
- O valor interpolado é texto vindo de fora e vai para o prompt do modelo: **isto é injeção de prompt por construção**. Não há defesa completa; o plano exige que a decisão fique escrita no módulo, e que o gatilho registre o payload bruto no histórico para que a execução seja auditável depois.

---

## Task 4: Ingress de webhook

**Arquivos:** `api/routes/hooks.py`, `services/trigger_firing.py`

- [ ] **Passo 1: Testes**

- `POST /hooks/{token}` desconhecido → **404**, e o corpo não pode distinguir "token não existe" de "gatilho desabilitado" (senão o endpoint vira oráculo de tokens válidos)
- gatilho desabilitado → 404 pelo mesmo motivo
- token válido → **202** com o `run_id`
- reenvio com a mesma chave de idempotência → **200** com a execução existente, e **nenhuma segunda execução criada**
- corpo acima de `WEBHOOK_MAX_BODY_BYTES` → **413** (D2)
- agente pausado → mesma recusa que a rota manual dá

- [ ] **Passo 2: Implementar**

Fora do prefixo `/api/v1` (§6.4). Reusa a criação de execução + `claim` + `abandon` da Fase 1 — não é um segundo caminho de execução.

A idempotência é do banco, não do código: o índice único é a garantia, e o `IntegrityError` é lido como "já existe" e respondido com a execução que existe. Um `SELECT` antes do `INSERT` é check-then-act e perde a corrida com o reenvio simultâneo, que é exatamente o caso que a idempotência existe para tratar.

- [ ] **Passo 3: Não registrar o caminho em log** (D3), e verificar isso com teste.

---

## Task 5: Rotas de gatilho e disparo manual

**Arquivos:** `api/routes/triggers.py`

`GET`/`POST` `/triggers`, `GET`/`PATCH`/`DELETE` `/triggers/{id}`, `POST` `/triggers/{id}/fire` (F2.3), e regeneração de token (D3).

**Atenção:** este é o primeiro `PATCH` da base. A Fase 1 não tem nenhum — foi por isso que `agent.status` e `tool.enabled` ficaram inalcançáveis pela API. Ao escrever o primeiro, considerar se `PATCH /agents/{id}` e `PATCH /tools/{id}` não deveriam entrar junto: são duas colunas que hoje só se altera por SQL.

O token **nunca** aparece em listagem. Ele é mostrado uma vez, na criação e na regeneração, com o mesmo cuidado do `ProviderOut` — que publica `configured: bool` e não tem campo capaz de conter uma chave.

---

## Task 6: Gatilho `agent_completion` — encadeamento (F2.4)

**Arquivos:** `services/chaining.py`, `tasks/chaining.py`, migração das colunas de cadeia

O terceiro tipo, e o mais delicado: é o único que **um agente dispara sozinho**, sem nada externo mediando. Todo mecanismo que impede um encadeamento de rodar para sempre está aqui.

- [ ] **Passo 1: Colunas de cadeia**

```sql
ALTER TABLE runs ADD COLUMN parent_run_id UUID REFERENCES runs(id) ON DELETE SET NULL;
ALTER TABLE runs ADD COLUMN chain_depth INT NOT NULL DEFAULT 0;
```

`parent_run_id` é o que torna a cadeia auditável de ponta a ponta — sem ele, um pipeline de cinco elos é cinco execuções soltas na lista.

- [ ] **Passo 2: Fora do caminho crítico (invariante I4)**

Ao término de uma execução, enfileirar `fire_completion_triggers(run_id)` — **uma task própria, depois do estado terminal escrito**. Não pode acontecer dentro do `finally` do `RunExecutor`: aquele bloco existe para garantir que nenhuma execução fique em `running`, e pendurar nele uma consulta a gatilhos e N enfileiramentos é transformar a garantia do I3 em algo que depende de encadeamento funcionar.

- [ ] **Passo 3: Seleção e disparo**

Gatilhos com `type='agent_completion'`, `source_agent_id` igual ao agente da execução, e `on_status` contendo o status final. Repare que `on_status` é um array e o default é `{succeeded}` — encadear a partir de uma falha é legítimo (um agente de notificação de erro) e precisa ser exprimível.

O `input_template` acessa a execução de origem, não um payload:

```
{{ source.output }}   {{ source.run_id }}   {{ source.status }}
```

- [ ] **Passo 4: As guardas, e um teste por guarda**

| Guarda | Comportamento |
| --- | --- |
| `chain_depth >= MAX_CHAIN_DEPTH` | O encadeamento cessa; a execução registra `chain_depth_exceeded`. **Não é falha da execução atual** — ela terminou bem, o que não aconteceu foi o próximo elo |
| Ciclo detectado no cadastro | **Aviso, não bloqueio.** Um agente que reprocessa até a validação passar é um ciclo intencional e legítimo; o requisito é que nenhum ciclo exista sem teto |
| Agente de destino pausado | A execução encadeada nasce `failed` com `agent_paused`, para que a cadeia permaneça **visível**. Silenciar o elo esconde o pipeline quebrado |

- [ ] **Passo 5: Idempotência do elo — a spec não fecha isto**

`fire_completion_triggers` é uma task Celery com `task_acks_late`, então **pode ser reentregue**, e uma reentrega criaria um segundo elo para cada gatilho. O índice único `(trigger_id, idempotency_key)` já existe para o webhook e serve aqui sem nada novo: **a chave é o `run_id` de origem**. O mesmo par (gatilho, execução de origem) produz um elo e só um, quantas vezes a task for entregue.

Isto não está na spec e é a diferença entre um pipeline confiável e um que duplica trabalho quando um worker morre na hora errada.

- [ ] **Passo 6: Commit**

```
feat: fire a chained run when an agent completes
```

---

## Task 7: Retentativa e soft time limit (F2.5)

Auditar o que existe antes de escrever: a Fase 1 **removeu** o `autoretry_for=(ConnectionError,)` porque `execute_run` não é idempotente e um retry reexecutava uma execução pela metade — e porque `ConnectionError` builtin não pega queda de socket de Postgres nem de Redis, então o retry quase nunca disparava. Com o `claim` no lugar, uma reentrega é recusada em vez de duplicar; é isso que torna a retentativa segura agora, e a task precisa dizer isso.

O tratamento de `SoftTimeLimitExceeded` da Fase 1 é **código morto**: a exceção herda de `Exception` e o handler amplo do `RunExecutor` a captura primeiro, então o código de erro `soft_time_limit_exceeded` nunca aparece em linha nenhuma. Corrigir aqui.

---

## Task 8: Tela `/triggers` (F2.6)

- Formulário por tipo — os campos de cron e de webhook não se sobrepõem
- **Preview de cron**: as próximas 5 ocorrências no timezone escolhido, calculadas pelo backend. Uma expressão cron é escrita errado com frequência e em silêncio; o preview é a única coisa que transforma isso em erro visível antes do primeiro disparo
- A URL do webhook copiável, mostrada uma vez
- Estado do gatilho: `next_run_at`, `last_run_at`, e link para as execuções que ele gerou
- **Visualização da cadeia** para `agent_completion`: qual agente dispara qual, e o aviso
  quando o cadastro fecha um ciclo. Uma cadeia que só existe como linhas numa tabela é
  ilegível exatamente quando alguém precisa entendê-la — depois que ela fez algo errado

Ofertar só o que funciona, como o seletor de provedor faz: um gatilho de um agente pausado deve dizer isso no cadastro.

---

## Verificação da fase

1. Suíte unitária verde sem tocar em provedor nem em rede
2. Suíte de integração com Postgres e Redis de pé — incluindo os dois testes de concorrência (seleção do tick, reenvio simultâneo de webhook)
3. **Ponta a ponta, que é o que prova a fase:** cadastrar um gatilho cron de 1 em 1 minuto, ver a execução aparecer sozinha na timeline; e `curl -X POST` no endpoint do webhook, ver a execução nascer com o payload interpolado no input
4. Reenviar o mesmo webhook e confirmar que **não** nasce uma segunda execução

---

## Riscos

| Risco | Mitigação |
| --- | --- |
| Cálculo de horário de verão errado, descoberto só em outubro | Casos da §3.6 cobertos por teste com relógio injetado, não por inspeção |
| Webhook público vira vetor de custo | Limite de corpo (D2) e, se necessário, limite de taxa por token |
| Token vazado por log ou proxy | Não registrar o caminho; rota de regeneração |
| Payload externo no prompt do modelo | Injeção de prompt é inerente ao recurso; payload bruto no histórico para auditoria |
| Tick sobreposto disparando em duplicidade | `FOR UPDATE SKIP LOCKED`, com teste de integração concorrente |
| Encadeamento em ciclo consumindo orçamento | `MAX_CHAIN_DEPTH` é a **única** barreira nesta fase — o teto de custo mensal é da Fase 4. Aviso de ciclo no cadastro, e o limite visível na interface |
| Reentrega de `fire_completion_triggers` duplicando elos | Idempotência com o `run_id` de origem como chave |
