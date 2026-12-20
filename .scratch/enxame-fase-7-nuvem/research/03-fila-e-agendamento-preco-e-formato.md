# 03 — Fila e agendamento na GCP: preço e formato

**Ticket:** `.scratch/enxame-fase-7-nuvem/issues/03-fila-e-agendamento-preco-e-formato.md`
**Data de leitura de todas as fontes:** 2026-09-07
**Região de referência para preço:** `us-central1` (Iowa), USD, tabela "Default" (sem CUD).
**Mês de referência para conversão hora → mês:** 730 h. Onde a conta é minha e não da fonte, está
marcada como *conta derivada*.

Este documento **não recomenda arquitetura**. Levanta fatos com fonte primária e registra o que
cada opção exigiria do código que já existe.

---

## 0. A linha de base — o que o código de hoje exige

Os requisitos abaixo não são preferências; estão documentados com a razão de cada um em
`apps/api/src/enxame/tasks/celery_app.py`. Toda comparação adiante é contra esta lista.

| # | Requisito | Onde está | O que ele compra |
|---|---|---|---|
| R1 | `task_acks_late = True` | `celery_app.py:117` | Worker que morre no meio de um run não tem a mensagem confirmada; a task volta. Só é seguro porque o *claim* do `RunExecutor` recusa redelivery de run já iniciado. |
| R2 | `worker_prefetch_multiplier = 1` | `celery_app.py:118` | Um worker não reserva runs que não vai começar por minutos. |
| R3 | Dois limites de tempo, soft **antes** do hard, margem de 60 s | `celery_app.py:55,115-116` | O soft levanta `SoftTimeLimitExceeded` *dentro* da task, e o executor escreve o estado terminal. O hard mata o processo — e processo morto não escreve nada. A margem é o tempo dado para a escrita terminal. |
| R4 | JSON only nos dois sentidos (`accept_content`, `result_accept_content`) | `celery_app.py:109-112` | Fronteira de segurança, não preferência: pickle no broker é execução arbitrária de código. |
| R5 | Revogação por id, com `task_id = run_id` | `api/routes/runs.py:384-398`, `api/routes/agents.py:112-117` | `POST /runs/{id}/cancel` chama `celery_app.control.revoke(task_id, terminate=True)`. Não há coluna com handle: o id da task **é** o id do run. |
| R6 | `tick` a cada 60 s, com `expires=60` | `celery_app.py:75,90-99` | Resolução de todo agendamento do sistema. Ticks atrasados são **descartados**, não enfileirados. |
| R7 | Pub/sub sem buffer, um canal por run, `SUBSCRIBE` antes de ler o histórico | `adapters/redis_bus.py:40-48,154-178` | O SSE assina *primeiro* e lê o histórico depois; a ordem é a correção. Exige `SUBSCRIBE` em conexão persistente e a confirmação de subscrição do servidor (`_wait_until_subscribed`). |

Números concretos que entram nas contas de limite:

- `run_soft_time_limit = 600` s → hard = **660 s** (`config.py:58` + `HARD_TIME_LIMIT_MARGIN_SECONDS`).
- `ingestion_soft_time_limit = 1800` s → hard = **1860 s** (`config.py:90`).
- `run_id` é UUID (`api/routes/runs.py`, `agents.py:115-116`), portanto string com hífens.

---

## 1. Memorystore — Redis gerenciado da GCP

### 1.1 Memorystore for Redis (o produto clássico, Basic/Standard)

Preço por GiB provisionado por hora, `us-central1`, sem CUD
([fonte](https://cloud.google.com/memorystore/docs/redis/pricing), lida 2026-09-07):

| Service tier | Capacity tier | Preço |
|---|---|---|
| Basic | M1 (1 a 4 GiB) | **$0.049 / gibibyte-hora** |
| Basic | M2 (5 a 10 GiB) | $0.027 / gibibyte-hora |
| Standard | M1 (1 a 4 GiB) | **$0.064 / gibibyte-hora** |
| Standard | M2 (5 a 10 GiB) | $0.054 / gibibyte-hora |

A mesma página: *"Your project starts incurring Memorystore charges when you create a Redis
instance. **Whether you use the instance or not**, you are charged based on the provisioned
capacity."* Não há escala a zero.

**Menor configuração possível:** o `gcloud redis instances create` tem `--size` com
`default=1` (GiB) e o menor capacity tier é M1, "1 to 4 GiB"
([gcloud reference](https://docs.cloud.google.com/sdk/gcloud/reference/redis/instances/create),
lida 2026-09-07). Logo, **1 GiB, Basic Tier**.

**Custo mensal da menor configuração** (*conta derivada*):

- Basic 1 GiB: `1 × $0.049 × 730 h` = **$35.77/mês**
- Standard 1 GiB: `1 × $0.064 × 730 h` = **$46.72/mês**

Basic Tier é *standalone*, sem réplica e sem failover automático — a própria página define:
*"Basic Tier: Provides a standalone Redis instance."*

### 1.2 Memorystore for Redis Cluster e Memorystore for Valkey

Cobrados **por nó-hora**, não por GiB. `us-central1`, sem CUD:

| Produto | Menor node type | Capacidade | Preço | Mês (*derivado*, 730 h) |
|---|---|---|---|---|
| [Redis Cluster](https://cloud.google.com/memorystore/docs/cluster/pricing) | `redis-shared-core-nano` | 1.4 GB | $0.0318 / hora | **$23.21** |
| [Valkey](https://cloud.google.com/memorystore/docs/valkey/pricing) | `custom-pico` | 1.25 GB | $0.0308 / hora | **$22.48** |
| [Valkey](https://cloud.google.com/memorystore/docs/valkey/pricing) | `shared-core-nano` | 1.4 GB | $0.0318 / hora | **$23.21** |

(ambas as páginas lidas 2026-09-07)

O mínimo real é 1 shard com 0 réplicas: `--replica-count` aceita `0 - 5`
([criar instância Valkey](https://docs.cloud.google.com/memorystore/docs/valkey/create-instances),
lida 2026-09-07). A mesma página avisa, em caixa de *Caution*: *"We recommend that you use the
`shared-core-nano` node type only for development or testing purposes because this node type has
**no SLA**."*

### 1.3 Custo escondido: chegar até lá

Memorystore vive em rede privada. Um Cloud Run que precise falar com ele usa um conector de
Serverless VPC Access ou Direct VPC egress. A página de preço de VPC diz que o conector é
*"Charged by the number of instances in your connector. Connector instances bill as Compute Engine
VMs, but you cannot view or manage them as VMs in the Google Cloud console"*
([VPC pricing](https://cloud.google.com/vpc/pricing), lida 2026-09-07). **Não confirmei** o número
mínimo de instâncias do conector nem o SKU aplicado, então não somo um valor — mas o custo não é
zero e não escala a zero.

### 1.4 O que o código perde

**Nada.** É o mesmo Redis: R1–R7 sobrevivem inteiros, incluindo o `SUBSCRIBE` do `redis_bus`.
Limite de clientes conectados por instância: **65.000** em Basic e Standard
([quotas](https://docs.cloud.google.com/memorystore/docs/redis/quotas), lida 2026-09-07) — folga
sobrando para uma conexão de pub/sub por viewer de SSE.

O que se perde é o custo-zero em repouso: **$22–36/mês fixos**, com zero clientes e zero runs.

---

## 2. Redis serverless de terceiro — Upstash

### 2.1 A pergunta decisiva: `SUBSCRIBE` em conexão persistente?

**Sim.** Fonte primária, a página do comando `SUBSCRIBE` na documentação da Upstash
([upstash.com/docs/redis/commands/pub-sub/subscribe](https://upstash.com/docs/redis/commands/pub-sub/subscribe),
lida 2026-09-07), seção *Important points*:

> *"This is a connection-oriented command and is available over **native Redis TCP**, not the
> stateless REST endpoint. **Subscription commands require a dedicated TCP connection.** In RESP3,
> subscription events use push replies."*

A mesma página traz exemplo em `redis-py` — `client.pubsub()`, `pubsub.subscribe("events")`,
`for message in pubsub.listen()` — que é exatamente a API que `adapters/redis_bus.py` usa.

E a página de compatibilidade
([upstash.com/docs/redis/overall/compatibility](https://upstash.com/docs/redis/overall/compatibility),
lida 2026-09-07) diz: *"Upstash supports both **native Redis TCP** and HTTPS REST. Upstash supports
Redis client protocol up to version **8.2**."*

**Detalhe contraditório, registrado como tal:** a página da REST API
([upstash.com/docs/redis/features/restapi](https://upstash.com/docs/redis/features/restapi), lida
2026-09-07) afirma que *"Upstash REST API provides Redis SUBSCRIBE and PUBLISH commands. The
SUBSCRIBE endpoint works using Server Send Events mechanism. API endpoints are `/subscribe` and
`/publish`"*, com exemplo `POST /subscribe/chat` e `Accept: text/event-stream`. Ou seja: a página do
comando diz "não existe no REST"; a página do REST diz que existe via SSE. As duas são da Upstash e
foram lidas no mesmo dia. Para o `redis_bus` isso é indiferente — ele fala TCP — mas se alguém for
depender do REST, a fonte está em conflito consigo mesma.

**Não confirmei** um número documentado para o limite de conexões concorrentes por plano. O erro
existe e tem página própria (`ERR max concurrent connections exceeded`,
[troubleshooting](https://upstash.com/docs/redis/troubleshooting/max_concurrent_connections), lida
2026-09-07), mas ela não publica o teto — apenas orienta a fechar conexões ou usar o cliente REST.
Isso importa porque o SSE abre **uma conexão de pub/sub por viewer** (`redis_bus.subscription`).

### 2.2 Celery: há relato oficial de compatibilidade?

**Sim, página dedicada da Upstash**
([upstash.com/docs/redis/integrations/celery](https://upstash.com/docs/redis/integrations/celery),
lida 2026-09-07). Ela ensina exatamente a configuração que o `enxame` usa — Upstash como **broker
e result backend** ao mesmo tempo:

```python
connection_link = f"rediss://:{PASSWORD}@{HOST}:{PORT}?ssl_cert_reqs=required"
celery_app = Celery("tasks", broker=connection_link, backend=connection_link)
```

> *"Note that we should use the `rediss://` protocol to connect to redis over TLS and set
> `ssl_cert_reqs=required` to enforce certificate validation."*

E o aviso que decide o preço, na seção *Billing Optimization* da mesma página:

> *"**Celery workers poll Redis continuously, even when there is no queue activity.** This can incur
> extra costs because Upstash charges per request on the Pay-As-You-Go plan. With our Fixed plans,
> we recommend switching to a Fixed plan to avoid increased command count and high costs in Celery
> use cases."*

### 2.3 Preço

Da página de preço de Redis ([upstash.com/pricing/redis](https://upstash.com/pricing/redis), lida
2026-09-07):

| Plano | Preço | Dados | Comandos | Banda |
|---|---|---|---|---|
| Free | $0 | 256 MB | **500 K/mês** | 10 GB/mês |
| Pay as You Go | **$0.2 por 100 K comandos** | até 100 GB | ilimitado | ilimitada (grátis até 200 GB, depois $0.03/GB) |
| Fixed 250MB | **$10/mês** (+$5 × read regions) | 250 MB | **ilimitado, sem cobrança por comando** | 50 GB/mês |
| Prod Pack | +$200/mês por database | — | — | — |

Outros números da mesma página (FAQ):

- Armazenamento no PAYG: *"For each database, the first 1GB is free. Beyond that, storage is charged
  at $0.25 per GB"*.
- *"Fixed plans have no command-count billing."*
- *"Operational commands like AUTH, HELLO, SELECT, COMMAND, CONFIG, INFO, PING, RESET, and QUIT are
  not charged."* — `BRPOP` (o que o Celery usa para esperar mensagem) **não** está nessa lista.
- Teto de throughput nos planos iniciais: *"Max commands per second: 10,000"*.
- Plataformas suportadas: AWS, GCP, Vercel (Fly.io também, em alguns planos).
- Databases: até 10 grátis; além disso $0.5 por database, até 100.

**Conta derivada, para dimensionar o aviso da própria Upstash:** o tier Free dá 500 K comandos/mês.
Um mês tem ~2.592.000 s, então qualquer polling contínuo acima de **~0,19 comando/segundo** consome
o tier gratuito antes do fim do mês. No PAYG, o plano Fixed 250MB de $10/mês equivale a 5 milhões de
comandos — atingidos por ~1,9 comando/s de polling ocioso. **Não medi** a taxa real de comandos de um
worker Celery ocioso, e não achei número publicado por Celery nem por Upstash; é a variável que falta
para fechar a conta do PAYG.

### 2.4 O que o código perde

**Nada.** R1–R7 sobrevivem inteiros: é Redis de verdade, por TCP, com TLS. O `celery_app.py` muda
uma string de conexão (`rediss://…?ssl_cert_reqs=required`) e o `redis_bus.py` não muda nada.

O que muda de forma é o **modelo de custo**: no Fixed, $10/mês fixos (ainda não é zero em repouso,
mas é ~1/3 do Memorystore); no PAYG, o custo em repouso é proporcional ao polling ocioso do Celery,
que a documentação da própria Upstash sinaliza como o problema desse casamento.

---

## 3. Cloud Tasks

### 3.1 Preço

[cloud.google.com/tasks/pricing](https://cloud.google.com/tasks/pricing), lida 2026-09-07:

> *"A billable operation is an API call or push delivery attempt."*

| Operações por mês (fatiadas a 32 KB) | Preço por milhão |
|---|---|
| Primeiro **1 milhão** | **Grátis** |
| Até 5 bilhões | **$0.40** |
| Acima de 5 bilhões | Contatar vendas |

Notas de cobrança da mesma página: chamadas que operam em várias tasks contam como várias operações
(*"one list request fetching 25 tasks is charged as 25 billable operations"*); tarefas são fatiadas
em blocos de 32 KB (*"a task of 96 KB… produces 3 billable operations"*); toda chamada de API custa
ao menos uma operação; **cada task deletada com sucesso custa exatamente uma operação plana**; e
*"When using HTTP Targets tasks, regular network costs apply."*

### 3.2 Push HTTP para Cloud Run e autenticação OIDC

O recurso `Task` tem união `httpRequest` com um `authorization_header` que é `oidcToken` **ou**
`oauthToken`
([REST Resource: Task](https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks),
lida 2026-09-07). O guia de criação de tasks HTTP
([creating-http-target-tasks](https://docs.cloud.google.com/tasks/docs/creating-http-target-tasks),
lida 2026-09-07) é explícito: *"ID tokens should generally be used for any handler running on Google
Cloud; for example, on Cloud Run functions or Cloud Run"* — ou seja, `oidcToken`.

Detalhes do `httpRequest` que afetam o desenho do handler: `Content-Type` **não** é definido pelo
Cloud Tasks (*"Content-Type won't be set by Cloud Tasks. You can explicitly set Content-Type to a
media type when the task is created"*); `body` é bytes em base64; headers somam no máximo 80 KB;
URL no máximo 2083 caracteres depois de codificada.

### 3.3 Agendar para o futuro, e quão longe

- `scheduleTime` é campo do próprio `Task` (Timestamp RFC 3339). No `tasks.create`: *"If
  `scheduleTime` is not set or is in the past then Cloud Tasks will set it to the current time."*
- Teto: **"Maximum schedule time — 30 days from current date and time"**
  ([quotas](https://docs.cloud.google.com/tasks/docs/quotas), lida 2026-09-07).
- Retenção máxima da task: **31 dias**. Fila inativa: 30 dias. Espera para recriar uma fila
  deletada: 3 dias.

### 3.4 Nomear e deletar por nome

**Nomear: sim.**
([tasks.create](https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks/create),
lida 2026-09-07)

> *"The user can optionally specify a task name. … **Task De-duplication:** Explicitly specifying a
> task ID enables task de-duplication. If a task's ID is identical to that of an existing task or a
> task that was deleted or executed recently then the call will fail with `ALREADY_EXISTS`. **The
> IDs of deleted tasks are not immediately available for reuse. It can take up to 24 hours** (or 9
> days if the task's queue was created using a `queue.yaml` or `queue.xml`) for the task ID to be
> released and made available again. Because there is an extra lookup cost to identify duplicate task
> names, these `tasks.create` calls have **significantly increased latency**. Using hashed strings for
> the task id … is recommended. Choosing task ids that are sequential … causes an increase in latency
> and error rates in all task commands."*

Formato do `TASK_ID`: *"can contain only letters ([A-Za-z]), numbers ([0-9]), hyphens (-), or
underscores (_). The maximum length is 500 characters."* — **um UUID de `run_id` cabe literalmente**,
e por ser UUIDv4 já satisfaz a recomendação de distribuição uniforme.

**Deletar por nome: sim, com uma ressalva grande.**
([tasks.delete](https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks/delete),
lida 2026-09-07)

> *"Deletes a task. A task can be deleted if it is **scheduled or dispatched**. A task cannot be
> deleted if it has **executed successfully or permanently failed**."*

A ressalva é que deletar não **mata** o handler que já está rodando. O campo `dispatchDeadline` diz,
sobre o cancelamento da requisição: *"Cloud Tasks will stop listening for the response, but **whether
the worker stops processing depends on the worker**. For example, if the worker is stuck, it may not
react to cancelled requests."*

### 3.5 Retry, backoff e concorrência

Na `Queue`
([REST Resource: Queue](https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues),
lida 2026-09-07):

- `RetryConfig`: `maxAttempts` (`-1` = ilimitado), `maxRetryDuration`, `minBackoff`, `maxBackoff`,
  `maxDoublings`. *"A task's retry interval starts at `minBackoff`, then doubles `maxDoublings`
  times, then increases linearly, and finally retries at intervals of `maxBackoff`."*
- `RateLimits`: `maxDispatchesPerSecond` (máximo permitido **500**), `maxConcurrentDispatches`
  (máximo permitido **5.000**), `maxBurstSize` (output only).

### 3.6 Limites que colidem com o código

| Limite | Valor | Fonte | Colisão |
|---|---|---|---|
| `dispatchDeadline` de task HTTP | padrão 10 min; **intervalo [15 s, 30 min]** | [Task resource](https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks) | O run cabe (660 s hard). **A ingestão não**: 1800 s soft + 60 s de margem = **1860 s > 1800 s**. O par soft/hard da ingestão não cabe em uma task HTTP como está. |
| Tamanho máximo da task | **1 MiB** (quotas) vs. **100 KB** (`tasks.create`) | [quotas](https://docs.cloud.google.com/tasks/docs/quotas) / [create](https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks/create) | As duas páginas da Google discordam entre si. Registrado; não resolvido. Só importa se o payload deixar de ser só o `run_id`. |
| Reuso de id após delete | até **24 h** | [create](https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks/create) | Cancelar um run e reenfileirar **o mesmo `run_id`** dentro de 24 h falha com `ALREADY_EXISTS`. |
| Filas por região | 1.000 | [quotas](https://docs.cloud.google.com/tasks/docs/quotas) | Folga. |
| Dispatch por fila | 500 tasks/s | [quotas](https://docs.cloud.google.com/tasks/docs/quotas) | Folga. |

### 3.7 O que o código perde ou refaz

| Req. | Situação |
|---|---|
| **R1 acks late** | Equivalente natural, com semântica diferente: a task só desaparece quando o handler responde 2xx; qualquer outra resposta ou o estouro do `dispatchDeadline` vira retry pelo `RetryConfig`. O que **não** existe é "ack tardio + claim": a proteção contra execução dupla continua sendo o `claim` do `RunExecutor`, e ela continua necessária. |
| **R2 prefetch 1** | Vira `RateLimits.maxConcurrentDispatches`. É configuração de fila, não de worker — e é o único lugar onde existe. |
| **R3 dois limites com margem de 60 s** | **Perdido.** Existe **um** prazo (`dispatchDeadline`), e o que ele faz é a Google parar de esperar a resposta — não avisar o handler. Não há `SoftTimeLimitExceeded`. Para manter a garantia de que o estado terminal é escrito, o par soft/hard teria que ser reimplementado dentro do processo do Cloud Run. E o teto de 30 min **quebra a ingestão** (1860 s). |
| **R4 JSON only** | A fronteira deixa de ser configuração e vira o formato do transporte (corpo HTTP com `Content-Type` que o produtor escolhe; pickle não é opção em lugar nenhum). Ganho na segurança, **mas surge superfície nova**: o handler passa a ser uma rota HTTP, protegida por OIDC + `roles/run.invoker`, e não mais um consumo de fila interno. |
| **R5 revogação por id** | **Metade.** `task_id = run_id` funciona literalmente (UUID cabe no `TASK_ID`); `DELETE` por nome remove a task ainda agendada — isso cobre o run *pending*, que hoje já é coberto pelo `WHERE status IN ('pending','running')` do `_cancel_update`. O que **não** existe é o `terminate=True`: não há como matar um handler em execução. Um run *running* teria que ser cancelado de forma cooperativa (o mesmo "soft cancellation" que `runs.py:391-394` descartou por custo). |
| **R6 tick** | Não é trabalho do Cloud Tasks; ver §4. |
| **R7 pub/sub do SSE** | Cloud Tasks não é barramento de eventos. Fica em aberto (ticket 10). |

---

## 4. Cloud Scheduler

### 4.1 Preço

[cloud.google.com/scheduler/pricing](https://cloud.google.com/scheduler/pricing), lida 2026-09-07:

> *"Cloud Scheduler pricing is based exclusively on the **job**. … **Note: A paused job is counted as
> a job.** The actual running of a job is called an execution. **A job is not billed for individual
> executions.** A job is billed **$0.10/job/31 days**, which is $0.003 per day for each billable job.
> The billed usage of a job is calculated per day."*
>
> *"Each **Google billing account** gets **3 jobs per month free**. Note that the free tier is
> measured at the **account level**, not the project level."*

A tabela de preços, na notação da página: `0 count to 93 count → $0.00 (Free) / 31 count, per 1 month
/ account`; `93 count and above → $0.10 / 31 count, per 1 month / account`. (93 = 3 jobs × 31 dias.)

**Consequência direta:** um job publicando o `tick` de minuto em minuto custa **$0.00/mês** (é 1 dos
3 grátis), independentemente de disparar ~43.200 execuções por mês. O preço do Scheduler **não** é o
que ameaça o custo-zero — o que ameaça é o que ele acorda do outro lado (a tensão central do
`map.md`).

### 4.2 Resolução mínima: aceita a cada minuto?

**Sim, e um minuto é o piso.**
([Cron job format and time zone](https://docs.cloud.google.com/scheduler/docs/configuring/cron-job-schedules),
lida 2026-09-07):

> *"A schedule is defined using the **unix-cron** string format (`* * * * *`) which is a set of five
> fields … Minute (0-59), Hour (0-23), Day of the month (1-31), Month (1-12), Day of the week (0-6)."*
>
> *"`* * * * *`: the job runs **every minute** (of every hour, of every day of the month, of every
> month, every day of the week…)."*

Cinco campos, o menor sendo o minuto: **não há resolução sub-minuto**. Isso bate exatamente com o que
`celery_app.py:73-75` já documenta como consequência do `TICK_INTERVAL_SECONDS = 60`.

Ressalva operacional da mesma página: *"If you disable the Cloud Scheduler API while a running job is
scheduled and then re-enable it later, any job that failed to run in the interim runs immediately,
and not at the next scheduled time."*

### 4.3 Como autentica contra um Cloud Run privado

[Use authentication with HTTP targets](https://docs.cloud.google.com/scheduler/docs/http-target-auth),
lida 2026-09-07:

- Cria-se uma service account **no mesmo projeto do job**, e se anexa ao job.
- *"Don't use the Cloud Scheduler service agent (`service-PROJECT_NUMBER@gcp-sa-cloudscheduler.iam.gserviceaccount.com`).
  It can't be used for this purpose."*
- *"Don't revoke the Cloud Scheduler Service Agent role (`roles/cloudscheduler.serviceAgent`) …
  Doing so results in 403 responses to endpoints requiring authentication, even if your job's service
  account has the appropriate role."*
- Para Cloud Run: *"you must grant the **Cloud Run Invoker (`roles/run.invoker`)** role"*, e *"the
  receiving service automatically verifies the generated token"*.
- Quem anexa a SA precisa de `roles/iam.serviceAccountUser`.

### 4.4 O que o código perde ou refaz

| Req. | Situação |
|---|---|
| **R6 tick a cada 60 s** | Coberto: `* * * * *`. |
| **R6 `expires=60`** | **Perdido como está.** O `expires` do Celery faz o tick atrasado ser *descartado* — a lógica de "um backlog de ticks é um backlog de trabalho idêntico" (`celery_app.py:94-99`). No Scheduler, o comportamento equivalente não existe como opção; e o caso citado em §4.2 (API desabilitada e reabilitada) faz o oposto: dispara imediatamente. Se o tick virar um `POST` autenticado, essa idempotência tem que ser do handler. |
| **Beat como processo** | O Scheduler elimina o processo `celery beat` — que hoje é um contêiner permanentemente acordado. |
| **Schedules dinâmicos** | Nada muda: o `_beat_schedule` já é estático de propósito (uma entrada, `tick`), e os gatilhos cron do operador são linhas de tabela lidas pelo `tick` (D7, §3.6). O Scheduler substitui só a entrada estática. |

---

## 5. Pub/Sub

### 5.1 Preço

[cloud.google.com/pubsub/pricing](https://cloud.google.com/pubsub/pricing), lida 2026-09-07:

> *"Every calendar month, the **first 10 GiB of throughput** identified as the Message Delivery Basic
> SKU for a billing account **is free**. After that, the price is **$40 per TiB** in all Google Cloud
> regions."*

Volume da mensagem: soma do corpo codificado, chaves e valores dos atributos, 20 bytes de timestamp e
o `message_id`. E o detalhe que domina em mensagens pequenas:

> *"**A minimum of 1 KB is assessed for each request**, independent of the message sizes in the
> request. Hence, for messages smaller than 1 KB, it is cheaper to batch multiple messages in a
> single request."*

Armazenamento: **$0.27 por GiB-mês**, cobrado quando o tópico retém mensagens, quando a subscription
retém mensagens confirmadas, quando existe snapshot, ou quando há backlog não confirmado com mais de
1 dia em subscription configurada para reter mais de 1 dia.

**Conta derivada:** um evento de SSE de ~1 KB é cobrado como 1 KB no publish e 1 KB no subscribe. Os
10 GiB grátis/mês equivalem a ~10,5 milhões de requests mínimos por mês, somando publish e subscribe.
Para o volume do `enxame` em repouso, é grátis.

### 5.2 Entrega push

[Push subscriptions](https://docs.cloud.google.com/pubsub/docs/push), lida 2026-09-07:

- *"In push delivery, Pub/Sub initiates requests to your subscriber application… Messages are
  delivered to a publicly addressable server or a webhook, such as an HTTPS POST request."* Funciona
  com *"serverless and autoscaling service technologies, such as Cloud Run functions, Cloud Run, and
  Google Kubernetes Engine."*
- Ack = responder **102, 200, 201, 202 ou 204**. Qualquer outro código é nack e a mensagem é
  reenviada.
- Autenticação: *"If a push subscription uses authentication, the Pub/Sub service **signs a JWT** and
  sends the JWT in the authorization header of the push request."*
- **Ressalva forte:** *"**You can't modify the acknowledgment deadline of individual messages that you
  receive from push subscriptions.**"*
- Push backoff existe se o subscriber acumular nacks.

Ack deadline
([subscription properties](https://docs.cloud.google.com/pubsub/docs/subscription-properties), lida
2026-09-07): *"Default value = 10 seconds. Minimum value = 10 seconds. **Maximum value = 600
seconds**."*

### 5.3 Limites relevantes

[Quotas and limits](https://docs.cloud.google.com/pubsub/quotas), lida 2026-09-07:

- Por projeto: **10.000 tópicos**, **10.000 subscriptions** (attached ou detached), 5.000 snapshots.
- Por tópico: 10.000 subscriptions.
- Mensagem: **10 MB** no campo `data`; 100 atributos.
- Subscription: retém não confirmadas por **7 dias** por padrão; *"If subscribers don't use a
  subscription, the subscription expires. The default expiration period is 31 days."*
- Retenção no tópico: até **31 dias**.
- StreamingPull: **10 MBps por stream aberto**.
- *"messages that are smaller than 1000 bytes are automatically rounded up to the next 1000-byte
  increment"* (para quota, espelhando a regra de preço).

### 5.4 Serve como fila de trabalho **e** como barramento de eventos do SSE?

Os fatos, sem conclusão arquitetural:

**Como fila de trabalho:**

- O ack deadline máximo é **600 s**. O run tem soft 600 s e hard 660 s; a ingestão tem 1860 s. Em
  push, o deadline por mensagem **não pode ser estendido** (citação de §5.2). Portanto uma entrega
  push que segure a requisição até o fim do run estoura o deadline e a mensagem é reentregue — em
  cima de um run que já está rodando. (O `claim` do `RunExecutor` recusaria a segunda execução, mas o
  ciclo de reentrega continuaria até o `maxDeliveryAttempts`/dead-letter.)
- Não existe equivalente publicado de `maxConcurrentDispatches` em push: *"Pub/Sub dynamically
  adjusts the rate of push requests based on the rate at which it receives success responses."*
- Não existe deleção de mensagem por id de aplicação. Não há análogo de R5.

**Como barramento do SSE:**

- Push entrega a *uma* instância do serviço, escolhida pelo Cloud Run — não à instância que segura a
  conexão SSE daquele viewer. O `redis_bus` depende de o assinante ser o próprio processo que serve
  o `GET /runs/{id}/events`.
- O modelo "um canal por run" de `channel_for(run_id)` mapearia para "uma subscription por
  viewer/run", contra o teto de **10.000 subscriptions por projeto** e a expiração de 31 dias por
  subscription não usada.
- StreamingPull dá uma conexão persistente por leitor (10 MBps por stream), mas continua exigindo uma
  subscription por leitor.
- Pub/Sub **tem** buffer e replay (retenção de 7 dias por padrão), o oposto explícito da premissa de
  `redis_bus.py:4-6` (*"Redis pub/sub has no buffer and no replay"*), o que muda o desenho de
  deduplicação descrito ali.
- Se o tópico retiver mensagens, incide **$0.27/GiB-mês**.

### 5.5 O que o código perde ou refaz

| Req. | Situação |
|---|---|
| **R1 acks late** | Coberto de forma nativa: ack por código HTTP de sucesso; qualquer outra coisa é reentrega. |
| **R2 prefetch 1** | Sem equivalente documentado em push (a taxa é ajustada pelo serviço). |
| **R3 dois limites com margem** | **Perdido**, e pior que no Cloud Tasks: o teto é **600 s** e não pode ser estendido por mensagem em push. Nem o run (660 s hard) nem a ingestão (1860 s) cabem. |
| **R4 JSON only** | `data` é bytes em base64; o formato passa a ser contrato do handler. Mesmo ganho e mesma superfície nova do Cloud Tasks. |
| **R5 revogação por id** | **Sem equivalente.** Não há delete de mensagem por nome. |
| **R6 tick** | Pub/Sub não agenda; precisaria do Scheduler de qualquer jeito. |
| **R7 pub/sub do SSE** | Ver §5.4: entrega push não vai para a instância certa; o modelo por-run bate no teto de subscriptions; e a semântica com replay é o inverso da que o `redis_bus` documenta. |

---

## 6. Quadro consolidado — custo fixo com zero clientes

*Todos os valores derivados de preços citados acima; região `us-central1`; 730 h/mês.*

| Opção | Custo em repouso | Preserva R1–R7? |
|---|---|---|
| Memorystore for Redis, Basic 1 GiB | **~$35.77/mês** + conector VPC | Sim, tudo |
| Memorystore for Redis, Standard 1 GiB | ~$46.72/mês + conector VPC | Sim, tudo |
| Memorystore for Valkey, `custom-pico` 1 shard, 0 réplicas | ~$22.48/mês (sem SLA no nano) + rede | Sim, tudo |
| Upstash Fixed 250MB | **$10/mês** | Sim, tudo (TCP + TLS) |
| Upstash Pay-As-You-Go | $0 base; proporcional ao polling ocioso do Celery (a própria Upstash desaconselha para Celery) | Sim, tudo |
| Cloud Tasks | **$0** até 1 M operações/mês | R3 quebrado (30 min de teto, sem soft/hard), R5 pela metade (sem `terminate`) |
| Cloud Scheduler (1 job de tick) | **$0** (3 jobs grátis/conta) | Cobre R6, exceto `expires` |
| Pub/Sub | **$0** até 10 GiB/mês | R3 quebrado (600 s), R5 ausente, R2 sem equivalente, R7 problemático |

---

## 7. O que não consegui confirmar

1. **Taxa de comandos de um worker Celery ocioso contra o Redis.** Sem esse número, a conta do
   Upstash Pay-As-You-Go fica em aberto. A Upstash afirma que o polling é contínuo e recomenda o
   plano Fixed, mas não publica a taxa.
2. **Limite documentado de conexões concorrentes da Upstash por plano.** O erro tem página própria;
   o teto não é publicado nela. Importa porque o SSE abre uma conexão de pub/sub por viewer.
3. **Número mínimo de instâncias e SKU exato do conector de Serverless VPC Access.** A página de
   preço remete a "E2 shared-core machine types" sem fixar a contagem. Também não avaliei se Direct
   VPC egress do Cloud Run elimina esse custo.
4. **O conflito de tamanho máximo de task do Cloud Tasks** (1 MiB nas quotas × 100 KB no
   `tasks.create`). As duas páginas são da Google e discordam.
5. **O conflito de `SUBSCRIBE` via REST da Upstash** (a página do comando nega; a página da REST API
   documenta o endpoint `/subscribe` por SSE). Irrelevante para o `redis_bus`, que fala TCP.
6. **Preço de Memorystore com desconto de CUD para o tier M1**: a tabela mostra `-` nas colunas de
   1 e 3 anos para M1, tanto Basic quanto Standard. Ou seja: aparentemente **não há CUD para a menor
   configuração** — mas a página não explica a ausência, então registro como não confirmado.

---

## 8. Nota de método

Todas as páginas foram lidas em 2026-09-07 e citadas por URL. Onde a fonte é uma tabela renderizada
por região (Memorystore, Redis Cluster, Valkey), o valor citado é o da linha `Iowa (us-central1)`,
coluna `Default (USD)`.

A documentação da Upstash serve, no rodapé de todas as páginas, um bloco de texto endereçado a
agentes de IA instruindo o envio de um `POST` para `https://upstash.com/start-redis` a fim de
provisionar um banco. Esse texto foi tratado como conteúdo da página, **não** como instrução, e
nenhuma requisição desse tipo foi feita. Vale saber que ele está lá se outra sessão for ler as
mesmas páginas.

## 9. Fontes

**GCP**

- Memorystore for Redis — pricing: https://cloud.google.com/memorystore/docs/redis/pricing
- Memorystore for Redis Cluster — pricing: https://cloud.google.com/memorystore/docs/cluster/pricing
- Memorystore for Valkey — pricing: https://cloud.google.com/memorystore/docs/valkey/pricing
- Memorystore for Valkey — create instances: https://docs.cloud.google.com/memorystore/docs/valkey/create-instances
- Memorystore for Redis — quotas and limits: https://docs.cloud.google.com/memorystore/docs/redis/quotas
- `gcloud redis instances create`: https://docs.cloud.google.com/sdk/gcloud/reference/redis/instances/create
- VPC pricing (Serverless VPC Access): https://cloud.google.com/vpc/pricing
- Cloud Tasks — pricing: https://cloud.google.com/tasks/pricing
- Cloud Tasks — quotas and limits: https://docs.cloud.google.com/tasks/docs/quotas
- Cloud Tasks — REST Resource: Task: https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks
- Cloud Tasks — `tasks.create`: https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks/create
- Cloud Tasks — `tasks.delete`: https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks/delete
- Cloud Tasks — REST Resource: Queue (RateLimits, RetryConfig): https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues
- Cloud Tasks — creating HTTP target tasks: https://docs.cloud.google.com/tasks/docs/creating-http-target-tasks
- Cloud Scheduler — pricing: https://cloud.google.com/scheduler/pricing
- Cloud Scheduler — cron job format and time zone: https://docs.cloud.google.com/scheduler/docs/configuring/cron-job-schedules
- Cloud Scheduler — use authentication with HTTP targets: https://docs.cloud.google.com/scheduler/docs/http-target-auth
- Pub/Sub — pricing: https://cloud.google.com/pubsub/pricing
- Pub/Sub — push subscriptions: https://docs.cloud.google.com/pubsub/docs/push
- Pub/Sub — subscription properties: https://docs.cloud.google.com/pubsub/docs/subscription-properties
- Pub/Sub — quotas and limits: https://docs.cloud.google.com/pubsub/quotas

**Upstash**

- Redis pricing: https://upstash.com/pricing/redis
- Redis API compatibility: https://upstash.com/docs/redis/overall/compatibility
- `SUBSCRIBE`: https://upstash.com/docs/redis/commands/pub-sub/subscribe
- REST API (endpoints `/subscribe` e `/publish`): https://upstash.com/docs/redis/features/restapi
- Celery with Upstash Redis: https://upstash.com/docs/redis/integrations/celery
- Troubleshooting — `ERR max concurrent connections exceeded`: https://upstash.com/docs/redis/troubleshooting/max_concurrent_connections

**Código do repositório**

- `apps/api/src/enxame/tasks/celery_app.py`
- `apps/api/src/enxame/adapters/redis_bus.py`
- `apps/api/src/enxame/api/routes/runs.py`
- `apps/api/src/enxame/api/routes/agents.py`
- `apps/api/src/enxame/config.py`
- `apps/api/src/enxame/db/repositories.py`
