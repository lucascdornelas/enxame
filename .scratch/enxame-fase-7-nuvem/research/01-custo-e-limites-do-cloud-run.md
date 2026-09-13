# Research 01 — Custo e limites reais do Cloud Run

**Resolve:** `.scratch/enxame-fase-7-nuvem/issues/01-custo-e-limites-do-cloud-run.md`
**Data da pesquisa:** 2026-09-07 — todos os preços e limites abaixo foram lidos nesta data.
**Fontes:** documentação oficial do Google Cloud (`cloud.google.com` / `docs.cloud.google.com`)
e a tabela de preços oficial do Cloud Run. Nada aqui vem de blog de terceiro.

> Este documento **levanta fatos**. Não recomenda arquitetura. Onde não consegui confirmar
> algo com fonte primária, está escrito explicitamente.

**Nota de leitura da tabela de preços.** A página `cloud.google.com/run/pricing` é interativa:
o número mostrado depende da região selecionada. Extraí os valores por região do payload da
própria página. Uso duas regiões de referência: **Iowa (`us-central1`, Tier 1)** e
**São Paulo (`southamerica-east1`, Tier 2)**, a segunda por ser a região brasileira.

---

## 1. Custo em repouso com `min-instances=0`

### 1.1 O serviço Cloud Run em si

**Não existe cobrança de base por serviço nem por revisão.** A tabela de preços do Cloud Run
lista exclusivamente CPU (vCPU-segundo), memória (GiB-segundo), requisições (por milhão),
GPU (por segundo) e disco efêmero (GiB-hora). Não há nenhuma linha de "por serviço", "por
revisão" ou "por deploy".
Fonte: [Cloud Run pricing](https://cloud.google.com/run/pricing) — lido 2026-09-07.

O modelo de cobrança padrão (`request-based billing`) cobra somente quando:

> "By default, Cloud Run only charges for the CPU and memory allocated to an instance when:
> The instance is *starting*. The instance is gracefully *shutting down* (handling the
> `SIGTERM` signal). At least one request is being processed by the instance."
> — [Cloud Run pricing → Billable instance time](https://cloud.google.com/run/pricing), 2026-09-07

E, decisivo para "custo zero em repouso":

> "*idle min instance* refers to *idle billable time* for instances kept warm using
> *minimum instances*. **Idle instances that are not minimum instances are not charged.**"
> — [Cloud Run pricing](https://cloud.google.com/run/pricing), nota de rodapé da tabela
> *Services (Requests-based billing)*, 2026-09-07

Confirmado também em:

> "For *request-based billing*, you are billed at a lower rate when instances are idle and
> waiting to process requests. **If min instances is set to `0`, you are not billed when
> instances are idle.**"
> — [Configure minimum instances](https://docs.cloud.google.com/run/docs/configuring/min-instances), 2026-09-07

**Conclusão factual:** com `request-based billing` (o padrão) + `min-instances=0` + zero
tráfego, o custo do Cloud Run é **literalmente zero**. O `max-instances` padrão é 100
([Configure maximum instances](https://docs.cloud.google.com/run/docs/configuring/max-instances):
*"By default, Cloud Run sets 100 instances for each revision."*, 2026-09-07).

**Ressalva importante:** isso vale para `request-based billing`. Com `instance-based billing`
o comportamento é outro — ver §3.

### 1.2 Artifact Registry (a imagem do contêiner)

Aqui **há** custo residual, e ele é o único custo fixo verdadeiro identificado.

| Item | Valor |
|---|---|
| Free tier de armazenamento | 0 a **0,5 GiB-mês grátis**, por **conta de faturamento** |
| Acima de 0,5 GiB | **$0,000136986 / GiB-hora** (≈ **$0,10 / GiB-mês**, a 730 h) |
| Transferência de dados *para dentro* do Google Cloud | grátis |
| Egresso dentro dos EUA/Canadá entre localidades | $0,01/GiB |
| Egresso para a internet (faixas por destino) | de $0,05 a $0,15/GiB |

Fonte: [Artifact Registry pricing](https://cloud.google.com/artifact-registry/pricing) — lido 2026-09-07.

Notas confirmadas na mesma página:
- *"Pricing applies to billing accounts, not individual Google Cloud projects"* — o free tier de
  0,5 GiB é **agregado por conta de faturamento**, não por projeto.
- *"The pricing is the same for both regional and multi-regional repositories."*
- Não há taxa por repositório.

A página de preços do Cloud Run reforça que isso é cobrança separada:

> "Artifact Registry has its own *free tier of storage*. If you deploy your source code or
> function to Artifact Registry and exceed the Artifact Registry free tier usage, you will
> incur charges for deploying your functions, **even when your use of Cloud Run falls within
> the free tier**." — [Cloud Run pricing](https://cloud.google.com/run/pricing), 2026-09-07

**Implicação numérica:** uma imagem Python/FastAPI típica passa fácil de 0,5 GiB somando
camadas de várias revisões. Cada GiB armazenado acima do free tier custa ~$0,10/mês. Não
consegui confirmar em fonte primária se o Artifact Registry cobra pelas camadas *deduplicadas*
ou pelo tamanho bruto somado de todas as tags — **isso ficou em aberto**.

### 1.3 Free tier mensal do próprio Cloud Run

Agregado por conta de faturamento, reseta todo mês, aplicado como desconto usando preço Tier 1
([Cloud Run pricing](https://cloud.google.com/run/pricing), 2026-09-07):

| Recurso | CPU grátis/mês | RAM grátis/mês | Requisições grátis/mês |
|---|---|---|---|
| Services — request-based billing | 180.000 vCPU-s | 360.000 GiB-s | **2 milhões** |
| Services — instance-based billing | 240.000 vCPU-s | 450.000 GiB-s | — |
| Jobs | 240.000 vCPU-s | 450.000 GiB-s | — |
| Worker pools | 384.204 vCPU-s | 728.744 GiB-s | — |

> "The free tier usage is aggregated across *projects* by *billing account* and resets every
> month; you are billed only for usage past the free tier."

Também: *"Requests are only billed when they reach the container after successfully being
authenticated, requests denied by IAM policy are not billed."* — relevante para o portão de
auth na borda do mapa: request bloqueado por IAM não é cobrado.

---

## 2. Cold start

### 2.1 O que a Google publica (e o que ela não publica)

**Não encontrei nenhum número oficial de latência de cold start por runtime.** A Google não
publica "X ms para Python/FastAPI" nem "Y ms para Node" em documentação primária. Procurei em
`run/docs/tips/general`, `run/docs/about-instance-autoscaling`, `run/docs/container-contract`,
`run/docs/about-execution-environments` e `run/docs/tips/java`. **Declaro isso explicitamente:
o ticket não pode receber uma "ordem de grandeza" com fonte primária da Google.**

O que **é** documentado e delimita a ordem de grandeza indiretamente:

- **Orçamento de startup:** *"your instances must listen for requests within 4 minutes after
  being started"* —
  [Container runtime contract](https://docs.cloud.google.com/run/docs/container-contract), 2026-09-07.
  Ou seja, 4 min é o teto duro, não a expectativa.
- **Fila de espera durante o cold start:** *"Requests will pend for up to 3.5 times average
  startup time of container instances of this service, or 10 seconds, whichever is greater."*
  — [Container runtime contract](https://docs.cloud.google.com/run/docs/container-contract) e
  [General development tips](https://docs.cloud.google.com/run/docs/tips/general), 2026-09-07.
  O piso de 10 s é a única pista quantitativa oficial: a Google trata "startup típico" como
  algo bem abaixo de 10 s.
- **Durante o startup a CPU é alocada e cobrada:** *"During this startup time, instances are
  allocated CPU."* — mesmo documento.

### 2.2 Ambiente de execução muda o cold start

> "The first generation execution environment is based on gVisor and features **fast cold
> start** […] Although the second generation execution environment generally performs faster
> under sustained load, it has **longer cold start times** than first generation for some
> services."
> — [About execution environments](https://docs.cloud.google.com/run/docs/about-execution-environments), 2026-09-07

Também relevante: *"Cloud Run jobs and worker pools only use the second generation"* — jobs e
worker pools **não** têm a opção de gen1.

Para services o padrão é `unspecified` (*"The default for Cloud Run services is unspecified"*),
o que significa que a Google escolhe.

### 2.3 Startup CPU boost

> "The *startup CPU boost* feature for revisions provides additional CPU during *instance
> startup time* and for **10 seconds after the instance has started**."
> — [Configure CPU limits for services](https://docs.cloud.google.com/run/docs/configuring/services/cpu), 2026-09-07

Tabela de boost (mesma fonte):

| Limite de CPU configurado | CPU com boost |
|---|---|
| 0–1 | 2 |
| 2 | 4 |
| 4 | 8 |
| 6 | 8 |
| 8 | 8 |

**Quanto custa:**

> "**You are charged for the allocated boosted CPU for the duration of the container startup
> time.** For example, if your container startup time is 15 seconds, and you allocate 2 CPU,
> with startup CPU boost, you'll be charged for 4 CPU during the (possibly shorter) instance
> startup time, including the 10 seconds after your container finished starting, and for 2 CPU
> during the rest of the container lifecycle."
> — mesma fonte, 2026-09-07

Ou seja, para o serviço padrão de 1 vCPU: você paga **2 vCPU** durante o startup + 10 s. Com
CPU a $0,000024/vCPU-s (request-based, Tier 1), um startup de 5 s + 10 s de graça custa
15 s × 1 vCPU extra = **$0,00036 por cold start**. Ao preço de 2 milhões de requisições
grátis, isso é ruído — mas é diferente de zero se o serviço acorda milhares de vezes/dia.

**Único número de ganho publicado pela Google** (e é para Java, não Python/Node):

> "Note: Enabling CPU Boost can result in a **50% startup time reduction**."
> — [Optimize Java applications for Cloud Run](https://docs.cloud.google.com/run/docs/tips/java), 2026-09-07

Não há afirmação equivalente para Python ou Node na documentação. **Não confirmado** se o boost
está ligado por padrão; a documentação de `--cpu-boost` / `--no-cpu-boost` descreve como
habilitar e desabilitar mas não declara o default.

---

## 3. CPU throttling fora de request — a pergunta decisiva (ticket 09)

### 3.1 O mecanismo, nas palavras da Google

Existem exatamente **duas** configurações de cobrança para *services*:

> "**Request-based billing (default)**: Cloud Run instances are only charged when they process
> requests, when they start, and when they shut down. […] This setting was previously called
> *CPU only allocated during request processing*.
>
> **Instance-based billing**: Cloud Run instances are charged for the entire lifecycle of
> instances, even when there are no incoming requests. Instance-based billing can be useful for
> running short-lived background tasks and other asynchronous processing tasks. This setting was
> previously called *CPU always allocated*."
> — [Billing settings for services](https://docs.cloud.google.com/run/docs/configuring/billing-settings), 2026-09-07

> "With *request-based billing*, **CPU is only allocated during request processing**. With
> *instance-based billing*, CPU is allocated for the entire container instance lifecycle."
> — mesma fonte

E o efeito prático sobre trabalho em background:

> "Selecting instance-based billing allocates CPU even outside of request processing, letting
> you execute **short-lived background tasks and other asynchronous processing work after
> returning responses**. For example: […] Using Go's Goroutines, Node.js async, Java threads,
> and Kotlin coroutines. Using application frameworks that rely on built-in scheduling or
> background functionalities."
> — mesma fonte

Note a redação: *"short-lived background tasks […] **after returning responses**"*. A Google
descreve o caso de uso como "terminar trabalho depois de responder", não "processo daemon que
vive por conta própria".

`gcloud`: `--no-cpu-throttling` liga instance-based billing; `--cpu-throttling` volta ao padrão.
Em YAML é a anotação `run.googleapis.com/cpu-throttling`; em Terraform, `cpu_idle` (comentário
literal do exemplo da própria doc: *"If true, garbage-collect CPU when once a request
finishes"*).

### 3.2 Um worker Celery consumindo de um broker roda? (a resposta em três partes)

**(a) Com `request-based billing` (padrão): não.** CPU só é alocada durante processamento de
request. Um loop de consumo de broker é trabalho fora de request; ele fica sem CPU.

**(b) Com `instance-based billing`: a CPU existe, mas a instância não sobrevive.** Este é o
ponto que mata o modelo de worker de hoje num *service* Cloud Run:

> "Even if the billing setting is set to *instance-based billing*, Cloud Run autoscaling is
> still in effect, and may terminate instances if they aren't needed to handle incoming traffic
> or current CPU utilization outside of requests. **An instance will never stay idle for more
> than 15 minutes after processing a request unless it is kept active using minimum
> instances.**"
> — [Billing settings for services](https://docs.cloud.google.com/run/docs/configuring/billing-settings), 2026-09-07

E, ainda mais decisivo, o gatilho de subir do zero:

> "For a service set to *instance-based billing*, Cloud Run autoscales the number of instances
> based on CPU utilization for the entire lifecycle of the container instance, **except when
> scaling to and from zero, where it only uses requests**."
> — mesma fonte

Traduzindo os dois fatos juntos: **uma mensagem chegando no broker não acorda um service Cloud
Run.** Só uma requisição HTTP faz um service sair do zero. E, uma vez acordado, ele morre em no
máximo 15 min sem requests, mesmo com CPU sempre alocada.

**(c) `instance-based billing` é compatível com escalar a zero? Sim, mas com um custo de cauda.**
A instância escala a zero (a doc é explícita: *"An instance will never stay idle for more than
15 minutes"*), porém enquanto ela existir você paga a taxa cheia:

> "For *instance-based billing*, you are billed **the default rate for the entire instance
> lifecycle**. The time from starting and shutting down includes when an instance is processing
> requests **or idle**. In other words, **even if min instances is set to `0`, you are still
> billed the default rate**."
> — [Configure minimum instances](https://docs.cloud.google.com/run/docs/configuring/min-instances), 2026-09-07

Ou seja: `instance-based billing` + `min-instances=0` chega a $0 quando não há instância, mas
**cada acordar arrasta até 15 minutos de cauda ociosa cobrada a preço cheio** (~$0,0182/instância
a 1 vCPU + 512 MiB, Tier 1 — cálculo em §3.4).

### 3.3 Para manter um worker vivo é preciso `min-instances >= 1`

> "Combining instance-based billing with a number of *minimum instances* results in a number of
> instances up and running with full access to CPU resources, **enabling background processing
> use cases**."
> — [Billing settings](https://docs.cloud.google.com/run/docs/configuring/billing-settings), 2026-09-07

E o contrato de runtime torna isso obrigatório:

> "If you have configured a number of *minimum instances*, **you must use instance-based
> billing** so that CPU is allocated *outside of requests*."
> — [Container runtime contract](https://docs.cloud.google.com/run/docs/container-contract), 2026-09-07

**`min-instances >= 1` e "custo zero em repouso" são mutuamente exclusivos.** Não há leitura
alternativa nas fontes.

Aviso adicional, relevante para um worker que segura uma task:

> "Idle instances, including those kept warm using *minimum instances*, **can be shut down at
> any time**. If you need to finish outstanding tasks before the container is terminated, you
> can trap SIGTERM to give an instance **10 seconds** grace time before it is stopped."
> — [Billing settings](https://docs.cloud.google.com/run/docs/configuring/billing-settings), 2026-09-07

10 s de graça contra um `run_soft_time_limit` de 600 s é um descompasso a registrar.

A própria Google aponta uma alternativa na mesma página:
*"Consider using Cloud Tasks for executing asynchronous tasks. Cloud Tasks automatically retries
failed tasks and supports running times up to 30 minutes."*

### 3.4 Quanto custa `instance-based billing` em repouso — números

Tabela de preços lida em 2026-09-07 ([Cloud Run pricing](https://cloud.google.com/run/pricing)):

**Services — instance-based billing** (preço padrão, sem CUD)

| Região | CPU (vCPU-s) | Memória (GiB-s) |
|---|---|---|
| Iowa `us-central1` (Tier 1) | $0,000018 | $0,000002 |
| São Paulo `southamerica-east1` (Tier 2) | $0,0000216 | $0,0000024 |

**Services — request-based billing** (preço padrão, sem CUD)

| Região | CPU ativa | CPU idle (min instance) | Mem ativa | Mem idle | Requisições |
|---|---|---|---|---|---|
| Iowa `us-central1` | $0,000024 | $0,0000025 | $0,0000025 | $0,0000025 | $0,40 / milhão |
| São Paulo `southamerica-east1` | $0,0000336 | $0,0000035 | $0,0000035 | $0,0000035 | $0,40 / milhão |

**Custo derivado de manter 1 instância viva o mês inteiro** (730 h = 2.628.000 s;
1 vCPU + 512 MiB; **aritmética minha sobre os preços de tabela, não um número publicado**):

| Configuração | Região | Bruto/mês | Menos free tier |
|---|---|---|---|
| `instance-based`, min-instances=1 | `us-central1` | $47,30 (CPU) + $2,63 (RAM) = **$49,93** | ≈ **$44,71** |
| `instance-based`, min-instances=1 | `southamerica-east1` | $56,76 + $3,15 = **$59,91** | — |
| `request-based`, min-instances=1 (idle) | `us-central1` | $6,57 (CPU) + $3,29 (RAM) = **$9,86** | ≈ **$8,51** |

Cauda ociosa de 15 min de uma instância `instance-based` (1 vCPU + 512 MiB, Tier 1):
900 s × ($0,000018 + 0,5 × $0,000002) = **$0,0171** por ciclo de acorda-e-morre.

> **Cuidado com o free tier:** a página diz *"The free tier is applied as a spending based
> discount using Tier 1 pricing"*, mas **não consegui confirmar** se segundos ociosos
> (idle rate) consomem a mesma cota de vCPU-segundos que os ativos. Os "menos free tier" acima
> assumem que sim. Verificar no Pricing Calculator antes de comprometer.

### 3.5 Cloud Run **worker pools** — o recurso desenhado exatamente para isso

Existe um terceiro tipo de recurso no Cloud Run, além de *services* e *jobs*, e ele é feito para
workload pull-based (Kafka, Pub/Sub pull, RabbitMQ).

> "Worker pools are a Cloud Run resource specifically designed for **performing continuous
> background work**. […] they **do not have a load balanced endpoint/URL and do not support
> autoscaling**."
> — [Deploy worker pools to Cloud Run](https://docs.cloud.google.com/run/docs/deploy-worker-pools), 2026-09-07

Escala é **manual**:

> "Manual scaling lets you set a specific instance count without requiring redeployment. […]
> Specify a value of `0` to disable the worker pool."
> `gcloud run worker-pools update WORKER_POOL --instances=0`
> — [Manual scaling for worker pools](https://docs.cloud.google.com/run/docs/configuring/workerpools/manual-scaling), 2026-09-07

Ou seja: **worker pool não escala a zero sozinho.** Ele fica no número de instâncias que você
fixar; `--instances=0` é um desligamento manual, não autoscaling. A Google oferece autoscaling
externo como add-on (Kafka Autoscaler, tutorial de autoscale por volume de fila do Pub/Sub —
[tutorial](https://docs.cloud.google.com/run/docs/tutorials/autoscale-workerpools-pubsub),
2026-09-07), o que significa "você escreve a lógica de escala".

**Preço de worker pools** ([Cloud Run pricing](https://cloud.google.com/run/pricing), 2026-09-07)
— mais barato que instance-based billing de services:

| Região | CPU (vCPU-s) | Memória (GiB-s) |
|---|---|---|
| Iowa `us-central1` (Tier 1) | $0,000011244 | $0,000001235 |
| São Paulo `southamerica-east1` (Tier 2) | $0,000013493 | $0,000001482 |

Free tier: 384.204 vCPU-s + 728.744 GiB-s por mês (a maior cota das quatro).

> **Discrepância não resolvida.** A própria página de preços traz o *Example 6: Background
> Worker*: worker pool em `europe-west1`, 1 vCPU + 512 MiB, *"configured to run a single
> instance for an entire month"* → *"$11.61 […] Without the vCPU/Memory free tier, the cost
> would be $16.83."* Minha aritmética com as tarifas listadas (que são idênticas em
> `europe-west1` e `us-central1`) dá **$31,17** bruto, não $16,83 — $16,83 corresponderia a
> ~394 h, não 730 h. O delta do free tier ($5,22) *bate exatamente* com as tarifas
> (384.204 × $0,000011244 + 728.744 × $0,000001235 = $5,22), então as tarifas estão certas e a
> divergência está no "entire month" do exemplo. **Não consegui reconciliar.** Antes de usar
> qualquer número de worker pool em decisão, rodar o Pricing Calculator.

Nota operacional: worker pools só rodam no ambiente de execução de 2ª geração, e o limite de
quota é 1.000 worker pools por projeto/região
([Quotas](https://docs.cloud.google.com/run/quotas), 2026-09-07).

### 3.6 Resumo factual da §3

| Pergunta | Resposta com fonte |
|---|---|
| Worker Celery roda com config padrão? | **Não.** CPU só alocada durante request. |
| Roda com `instance-based billing` (`--no-cpu-throttling`)? | CPU existe, mas a instância morre em ≤15 min sem request, e **só requests HTTP a acordam do zero**. |
| Mensagem no broker acorda o service? | **Não.** *"scaling to and from zero, where it only uses requests"*. |
| Existe config que mantém o worker vivo? | `instance-based billing` + `min-instances >= 1` (obrigatório pelo container contract). |
| Ela escala a zero? | **Não.** É exatamente a definição de não escalar a zero. |
| Custo dela em repouso? | ~$49,93/mês bruto (1 vCPU/512 MiB, `us-central1`); ~$59,91 em São Paulo. |
| Existe recurso dedicado a worker pull-based? | Sim, **worker pools** — mas escala manual, sem autoscaling nativo, sem scale-to-zero automático. |

---

## 4. Timeout de request e conexões SSE

### 4.1 Os números

| Item | Valor | Fonte |
|---|---|---|
| Timeout de request **padrão** | **5 minutos (300 s)** | [Request timeout](https://docs.cloud.google.com/run/docs/configuring/request-timeout) |
| Timeout de request **máximo** | **60 minutos (3600 s)** | idem; confirmado em [Quotas](https://docs.cloud.google.com/run/quotas): *"Maximum time before timeout — 60 minutes — per request"* |
| O que acontece ao estourar | *"the network connection to the service will be closed and an **error 504** is returned"* | [Request timeout](https://docs.cloud.google.com/run/docs/configuring/request-timeout) |

Todos lidos em 2026-09-07.

Duas ressalvas da mesma página:
- A instância **não** é terminada quando o request estoura: *"the container instance itself isn't
  terminated—it may continue processing the request, which could interfere with handling other
  requests."*
- Conexões acima de 15 minutos devem ter lógica de retry e idempotência (recomendação explícita
  da doc).

E do container contract:

> "Your container must send a response within the time specified in the request timeout setting
> after it receives a request, **including the container startup time**. Otherwise the request is
> ended and a 504 error is returned."
> — [Container runtime contract](https://docs.cloud.google.com/run/docs/container-contract), 2026-09-07

O startup conta contra o timeout. Relevante para `/api/stream/[runId]` num cold start.

### 4.2 SSE especificamente

A Google **não tem página dedicada a SSE**. A página de WebSockets é a fonte primária mais
próxima, e o tratamento é o mesmo (stream = request HTTP longo):

> "WebSockets applications are supported on Cloud Run with no additional configuration required.
> However, **WebSockets streams are HTTP requests, which are still subject to the request timeout
> configured for your service**."
>
> "WebSockets requests are treated as long-running HTTP requests in Cloud Run. They are subject to
> request timeouts (currently up to 60 minutes and defaults to 5 minutes) **even if your
> application server does not enforce any timeouts**. Accordingly, if the client keeps the
> connection open longer than the required timeout configured for the Cloud Run service, **the
> client will be disconnected when the request times out**. Therefore, WebSockets clients
> connecting to Cloud Run should handle reconnecting to the server if the request times out."
> — [Using WebSockets](https://docs.cloud.google.com/run/docs/triggering/websockets), 2026-09-07

**Cobrança durante o stream** (importante e favorável):

> "A Cloud Run instance that has any open WebSocket connection is **considered active, so CPU is
> allocated** and the service is **billed as instance-based billing**."
> — mesma fonte, 2026-09-07

Ou seja: enquanto o SSE está aberto, o request está "em voo", a CPU está alocada e o
throttling não se aplica — mas você paga a tarifa de instância pelo tempo todo. Isso significa
que **trabalho em background disparado por uma conexão SSE aberta roda**, sem precisar de
`--no-cpu-throttling`.

**Contra o `run_soft_time_limit` de 600 s do projeto:** 600 s < 3600 s, então uma run que dure o
limite soft cabe dentro do timeout máximo do Cloud Run — mas **não** dentro do padrão de 300 s.
O timeout precisaria ser elevado explicitamente.

### 4.3 O tamanho da resposta em streaming

> "Maximum HTTP/1 response size — 32 MiB per response — **Limit applies if not using
> `Transfer-Encoding: chunked` or streaming.**"
> — [Quotas](https://docs.cloud.google.com/run/quotas), 2026-09-07

Resposta em streaming (o caso do SSE) **não** está sujeita ao teto de 32 MiB.

---

## 5. Limite de tamanho de request (upload) — `document_max_bytes` = 20 MiB

| Item | Limite | Nota da doc |
|---|---|---|
| Maximum HTTP/1 request size | **32 MiB por request** | *"Limit applies if using HTTP/1 server. **No limit if using HTTP/2 server.**"* |
| Maximum HTTP/1 response size | 32 MiB por response | *"Limit applies if not using `Transfer-Encoding: chunked` or streaming."* |

Fonte: [Cloud Run quotas and limits](https://docs.cloud.google.com/run/quotas) — lido 2026-09-07.

**20 MiB < 32 MiB: cabe.** O item "não yet specified" do mapa (*"`document_max_bytes` de 20 MiB
contra o limite de request do Cloud Run. Pode não caber; ninguém conferiu."*) está resolvido:
cabe, com folga de 12 MiB, mesmo em HTTP/1. Em HTTP/2 end-to-end não há limite documentado.

**Porém — o caminho importa.** Se o upload passar por Firebase Hosting (§8), há um timeout de
60 s no caminho, não um limite de tamanho. Não encontrei na documentação do Firebase Hosting um
limite de tamanho de corpo de request para rewrites a Cloud Run — **não confirmado**.

---

## 6. Concorrência por instância e pool de conexão de banco

### 6.1 Os números

| Item | Valor | Fonte |
|---|---|---|
| Concorrência padrão (gcloud/Terraform) | *"80 times the number of vCPUs"* | [About concurrency](https://docs.cloud.google.com/run/docs/about-concurrency) |
| Concorrência padrão (Console) | 80 | idem |
| Máximo para *services* | **1.000 por instância** | idem + [Quotas](https://docs.cloud.google.com/run/quotas) |
| Máximo de streams HTTP/2 | 100 por conexão de cliente HTTP/2 | [Quotas](https://docs.cloud.google.com/run/quotas) |
| Máximo de conexões abertas | 50.000 por instância por tipo de egresso | idem |
| Conexões de saída | 700/s e 5.000/min por instância | idem |
| Requests de entrada | 800/s por porta HTTP/1 por instância | idem |

Todos lidos em 2026-09-07.

Sobre `concurrency=1`:

> "a concurrency of `1` is likely to negatively affect scaling performance, because many
> instances will have to start up to handle a spike in incoming requests."
> — [About concurrency](https://docs.cloud.google.com/run/docs/about-concurrency), 2026-09-07

### 6.2 Interação com pool de conexão de banco

**A página de concorrência não trata de pools de conexão.** Verifiquei
`run/docs/about-concurrency` inteira; não há orientação sobre conexões de banco lá. **Declaro
isso explicitamente: não consegui confirmar, em fonte primária de Cloud Run, uma regra de
dimensionamento de pool em função de concorrência.**

Os fatos que a documentação **dá** e que restringem o cálculo:

- O número máximo de instâncias simultâneas de um service é o `max-instances` (padrão **100**;
  [Configure maximum instances](https://docs.cloud.google.com/run/docs/configuring/max-instances),
  2026-09-07). Cada instância abre seu próprio pool.
- Logo, o teto de conexões ao banco é `max-instances × tamanho_do_pool_por_instância`, e o padrão
  de 100 instâncias é o multiplicador que importa.
- Limite de conexões abertas por instância: 50.000 (irrelevante na prática aqui).
- A documentação de Firebase Hosting recomenda explicitamente, ao expor Cloud Run:
  *"Consider applying a maximum instance limit to prevent unexpected scaling."*
  — [Serve dynamic content with Cloud Run](https://firebase.google.com/docs/hosting/cloud-run), 2026-09-07.
- Com `request-based billing`, uma instância ociosa tem a CPU cortada: um pool que faça keepalive
  ou health-check de conexão em thread de fundo **não roda** entre requests. Isso não está dito
  na doc de concorrência, mas decorre diretamente da §3.1.

---

## 7. Cloud Run Jobs (candidato a `alembic upgrade head`)

### 7.1 Como executam

> "a Cloud Run job only runs its tasks and exits when finished. **A job does not listen for or
> serve requests.**"
>
> "Each task runs one container instance and can be configured to retry in case of failure. […]
> Each task is aware of its index, which is stored in the `CLOUD_RUN_TASK_INDEX` environment
> variable. The overall count of tasks is stored in the `CLOUD_RUN_TASK_COUNT` environment
> variable."
>
> "By default, the tasks execute in parallel."
> — [Create jobs](https://docs.cloud.google.com/run/docs/create-jobs), 2026-09-07

Execução via `gcloud run jobs execute`, ou disparada por Cloud Scheduler / Workflows.

### 7.2 Timeout

> "By default, each task runs for a maximum of **10 minutes**. You can modify the default value
> by changing the task timeout setting, **up to 168 hours (7 days)**. […] For tasks using GPUs,
> the maximum available timeout is 1 hour."
> — [Create jobs](https://docs.cloud.google.com/run/docs/create-jobs), 2026-09-07

Confirmado em [Quotas](https://docs.cloud.google.com/run/quotas): *"Maximum tasks timeout value —
168 hours (7 days), or 1 hour if using GPUs"*. Também: máximo de 1.000 execuções de job rodando
por projeto/região, e retenção de 1.000 execuções concluídas por job (as mais antigas são
apagadas automaticamente).

### 7.3 Preço

> "Cloud Run jobs are billed at the **Instance-based billing** rate, for the entire lifetime of
> any instance started, **with a minimum of 1 minute**."
> — [Cloud Run pricing](https://cloud.google.com/run/pricing), 2026-09-07

Também: *"Unlike Cloud Run services, all Cloud Run jobs have instance-based billing."*
— [Billing settings](https://docs.cloud.google.com/run/docs/configuring/billing-settings), 2026-09-07.

Tarifa (mesma tabela de instance-based):

| Região | CPU (vCPU-s) | Memória (GiB-s) |
|---|---|---|
| Iowa `us-central1` (Tier 1) | $0,000018 | $0,000002 |
| São Paulo `southamerica-east1` (Tier 2) | $0,0000216 | $0,0000024 |

Free tier: 240.000 vCPU-s + 450.000 GiB-s por mês.

**Custo de um `alembic upgrade head`:** cobrança mínima de 1 minuto. A 1 vCPU + 512 MiB, Tier 1:
60 × ($0,000018 + 0,5 × $0,000002) = **$0,00114** por execução. A própria Google publica um
exemplo comparável (*Example 5: Batch Job Processing*, `europe-west1`, 730 execuções/mês de
1 min, 1 vCPU/512 MiB): **"$0.00"** com free tier, **$0,45** sem. Custo desprezível.

Nota: jobs só rodam no ambiente de execução de 2ª geração — cold start potencialmente mais lento
que gen1 ([About execution environments](https://docs.cloud.google.com/run/docs/about-execution-environments),
2026-09-07).

---

## 8. Firebase Hosting

### 8.1 Custo

[Firebase pricing](https://firebase.google.com/pricing) — lido 2026-09-07:

| Item | Spark (grátis) | Blaze (pay-as-you-go) |
|---|---|---|
| Armazenamento (Hosting) | 10 GB | grátis até 10 GB, depois **$0,026/GB** |
| Transferência de dados | **360 MB/dia** | grátis até 360 MB/dia, depois **$0,15/GB** |
| Domínio customizado + SSL | incluído | incluído |
| Múltiplos sites por projeto | incluído | incluído |

A página também diz, sobre o Blaze: *"No-cost usage from Spark plan included"* — ou seja, o tier
grátis continua valendo no plano pago.

**Ponto de atenção:** 360 MB/dia é a cota grátis de transferência. Ela é medida diariamente
(*"No-cost limits are enforced daily and refreshed at midnight"*). Não confirmei se um SPA Vite
de alguns centenas de KB com poucos usuários fica abaixo disso — depende do tráfego, mas a ordem
de grandeza (360 MB/dia ≈ 1.000 carregamentos de um bundle de 350 KB) é confortável para um
único operador.

Um projeto que usa Cloud Run **precisa** do Blaze de qualquer forma (Cloud Run não existe no
Spark).

### 8.2 Rewrite para um serviço Cloud Run no mesmo domínio

Sintaxe literal da documentação
([Serve dynamic content with Cloud Run](https://firebase.google.com/docs/hosting/cloud-run),
2026-09-07):

```json
"hosting": {
  "rewrites": [{
    "source": "/helloworld",
    "run": {
      "serviceId": "helloworld",   // "service name" (from when you deployed the container image)
      "region": "us-central1",     // optional (if omitted, default is us-central1)
      "pinTag": true               // optional
    }
  }]
}
```

Deploy: `firebase deploy --only hosting`.

Resultado: o contêiner fica alcançável em `PROJECT_ID.web.app/`, `PROJECT_ID.firebaseapp.com/` e
em qualquer domínio customizado conectado — **mesma origem que os assets estáticos**. Não há CORS
nem subdomínio de API separado.

**Regiões suportadas para rewrite** (lista literal da doc, 2026-09-07): `asia-east1`,
`asia-east2`, `asia-northeast1/2/3`, `asia-south1/2`, `asia-southeast1/2/3`,
`australia-southeast1/2`, `europe-central2`, `europe-north1`, `europe-southwest1`,
`europe-west1/2/3/4/6/8/9/12`, `me-central1/2`, `me-west1`, `northamerica-northeast1/2`,
**`southamerica-east1`**, `southamerica-west1`, `us-central1`, `us-east1/4/5`, `us-south1`,
`us-west1/2`. São Paulo está na lista.

Para melhor desempenho a Google recomenda colocar o serviço em `us-west1`, `us-central1`,
`us-east1`, `europe-west1` ou `asia-east1`.

**`pinTag: true`:** *"your static Hosting resources and configuration will be pinned to the most
recent revision of the Cloud Run service, at the time of deploy. If you roll back a version of
your site, the revision of the 'pinned' Cloud Run service is also rolled back."* Cuidado
documentado: *"This feature relies on Cloud Run tags, which have a limit of 1000 tags per service
and 2000 tags per region. This means that after hundreds of deploys, the oldest versions of a
site may stop working."*

### 8.3 O limite que mais importa no rewrite

> "**Note: Firebase Hosting is subject to a 60-second request timeout.** If your app requires
> more than 60 seconds to run, you'll receive an HTTPS status code **504 (request timeout)**. To
> support dynamic content that requires longer compute time, consider using an App Engine
> flexible environment."
> — [Serve dynamic content with Cloud Run](https://firebase.google.com/docs/hosting/cloud-run), 2026-09-07

**Este é um fato de alto impacto para os tickets 15 e 17.** O Cloud Run aceita request de até
60 **minutos**, mas o Firebase Hosting corta em 60 **segundos**. Uma conexão SSE de
`/api/stream/[runId]` roteada *através* de um rewrite do Firebase Hosting morre com 504 em 60 s,
independentemente do timeout configurado no Cloud Run.

Não encontrei na documentação do Firebase Hosting nenhuma exceção a esse timeout para respostas
em streaming / `text/event-stream`. **Não confirmado** se SSE recebe tratamento diferente; a
nota é escrita de forma incondicional.

---

## 9. Achados adicionais que apareceram na leitura

- **Budget spend caps (Preview).** *"If you configure Cloud Billing Budget spend caps […] those
  caps automatically apply to all Cloud Run resource types in your project. […] When you hit a
  spend cap, Google Cloud pauses all Cloud Run workloads"* — services retornam 5xx, jobs falham
  ao iniciar, worker pools param.
  [Billing settings](https://docs.cloud.google.com/run/docs/configuring/billing-settings), 2026-09-07.
  Feature em Preview, sujeita a "Pre-GA Offerings Terms".
- **Recommender automático.** *"Recommender automatically looks at traffic received by your Cloud
  Run service over the past month, and will recommend switching from request-based billing to
  instance-based billing, if this is cheaper."* — mesma fonte.
- **Healthcheck probes forçam instance-based billing.** *"If you use healthcheck probes, you must
  use instance-based billing for every probe."* — mesma fonte. Ou seja, ligar liveness probe num
  service anula o custo-zero em repouso.
- **Shutdown:** 10 s entre `SIGTERM` e `SIGKILL`, com CPU alocada e cobrada durante esse período.
  Em gen1, *"if the instance does not trap the SIGTERM signal, it is immediately shut down"*.
  [Container runtime contract](https://docs.cloud.google.com/run/docs/container-contract), 2026-09-07.
- **Deleção automática de revisões:** *"Number of revisions after which any non-addressable
  revisions are automatically deleted in historical order — 1000 per service"*.
  [Quotas](https://docs.cloud.google.com/run/quotas), 2026-09-07.
- **Limites de recursos por instância:** máximo 32 GiB de memória e 8 vCPU por instância; padrão
  1 vCPU e 512 MiB. [Quotas](https://docs.cloud.google.com/run/quotas) e
  [Container runtime contract](https://docs.cloud.google.com/run/docs/container-contract), 2026-09-07.
- **Existe um quarto tipo de recurso, "Instances"**, com tabela de preços própria
  ($0,00000027/vCPU-s e $0,00000193/GiB-s em `us-central1`) e limite de **100 por projeto e
  região**, concorrência máxima de 80 por instância e tempo máximo de execução contínua de 7 dias
  antes de reinício automático. Não investiguei o que é — está fora do escopo do ticket, mas
  aparece nas mesmas tabelas e pode confundir a leitura de preço.
  [Cloud Run pricing](https://cloud.google.com/run/pricing) e
  [Quotas](https://docs.cloud.google.com/run/quotas), 2026-09-07.
- **Egresso de rede** não está na tabela do Cloud Run: *"Outbound internet data transfer uses the
  Premium Network Service Tier and is charged at Google Cloud networking pricing with a free tier
  of 1 GiB free data transfer within North America per month."*
  [Cloud Run pricing](https://cloud.google.com/run/pricing), 2026-09-07.

---

## 10. O que ficou sem confirmação

Listado explicitamente, conforme pedido pelo ticket:

1. **Latência de cold start para Python/FastAPI e Node.** A Google não publica números por
   runtime em nenhuma página que encontrei. Só há: teto de 4 min para o startup, piso de 10 s na
   fila de pending, "gen1 = fast cold start / gen2 = longer", e "até 50% de redução com CPU boost"
   — este último **apenas para Java**.
2. **Se `startup CPU boost` está ligado por padrão.** A doc descreve como ligar e desligar mas
   não declara o default.
3. **Se o free tier de vCPU-segundos é consumido por segundos ociosos** (idle rate) da mesma
   forma que pelos ativos.
4. **A discrepância do *Example 6* de worker pools** ($16,83/mês declarado vs. $31,17 derivado das
   tarifas para 730 h). As tarifas unitárias estão confirmadas por aritmética independente do free
   tier; o "entire month" do exemplo é que não fecha.
5. **Se o Artifact Registry cobra camadas deduplicadas ou o somatório bruto por tag.**
6. **Limite de tamanho de corpo de request através de um rewrite do Firebase Hosting.** A doc
   documenta o timeout de 60 s mas não um limite de bytes.
7. **Se SSE/`text/event-stream` recebe tratamento especial no timeout de 60 s do Firebase
   Hosting.** A nota é escrita de forma incondicional; não achei exceção documentada.
8. **Orientação oficial de dimensionamento de pool de conexão de banco em função da concorrência
   do Cloud Run.** A página de concorrência não trata do assunto.

---

## Índice de fontes (todas lidas em 2026-09-07)

| # | Documento | URL |
|---|---|---|
| 1 | Cloud Run pricing | https://cloud.google.com/run/pricing |
| 2 | Billing settings for services | https://docs.cloud.google.com/run/docs/configuring/billing-settings |
| 3 | Container runtime contract | https://docs.cloud.google.com/run/docs/container-contract |
| 4 | Cloud Run quotas and limits | https://docs.cloud.google.com/run/quotas |
| 5 | Configure request timeout | https://docs.cloud.google.com/run/docs/configuring/request-timeout |
| 6 | Using WebSockets | https://docs.cloud.google.com/run/docs/triggering/websockets |
| 7 | About concurrency | https://docs.cloud.google.com/run/docs/about-concurrency |
| 8 | Configure minimum instances | https://docs.cloud.google.com/run/docs/configuring/min-instances |
| 9 | Configure maximum instances | https://docs.cloud.google.com/run/docs/configuring/max-instances |
| 10 | About instance autoscaling | https://docs.cloud.google.com/run/docs/about-instance-autoscaling |
| 11 | Configure CPU limits (startup CPU boost) | https://docs.cloud.google.com/run/docs/configuring/services/cpu |
| 12 | About execution environments | https://docs.cloud.google.com/run/docs/about-execution-environments |
| 13 | General development tips | https://docs.cloud.google.com/run/docs/tips/general |
| 14 | Optimize Java applications | https://docs.cloud.google.com/run/docs/tips/java |
| 15 | Create jobs | https://docs.cloud.google.com/run/docs/create-jobs |
| 16 | Deploy worker pools | https://docs.cloud.google.com/run/docs/deploy-worker-pools |
| 17 | Manual scaling for worker pools | https://docs.cloud.google.com/run/docs/configuring/workerpools/manual-scaling |
| 18 | Autoscale worker pools on Pub/Sub volume | https://docs.cloud.google.com/run/docs/tutorials/autoscale-workerpools-pubsub |
| 19 | Artifact Registry pricing | https://cloud.google.com/artifact-registry/pricing |
| 20 | Firebase pricing | https://firebase.google.com/pricing |
| 21 | Firebase Hosting — serve dynamic content with Cloud Run | https://firebase.google.com/docs/hosting/cloud-run |
