# Research 04 — Onde hospedar o Langfuse

**Ticket:** `.scratch/enxame-fase-7-nuvem/issues/04-onde-hospedar-o-langfuse.md`
**Data de leitura de todas as fontes:** 2026-09-07
**Status:** levantamento de fatos. **Nenhuma recomendação é feita aqui**, por instrução do ticket.

Toda linha de preço e de requisito abaixo tem link. Onde não consegui confirmar, está escrito
**NÃO CONFIRMADO** com o que falta.

---

## 0. O que o próprio repositório já fixa (confirmado lendo o código)

Confirmei no repo o que o ticket afirma:

- `apps/api/pyproject.toml:44` — `"langfuse>=4.14.4"`. O SDK **é** 4.x.
- `apps/api/src/enxame/adapters/tracing.py:64-77` — importa `from langfuse import Langfuse` e
  `from langfuse.langchain import CallbackHandler`, instancia o cliente com
  `public_key`/`secret_key`/`host` explícitos e devolve `[CallbackHandler()]`.
- `apps/api/src/enxame/adapters/tracing.py:15-18` — *"**Self-hosted, never SaaS by accident.**
  `LANGFUSE_HOST` is required alongside the keys rather than defaulting to Langfuse's cloud.
  CA1 says nothing leaves the operator's machine without them choosing it."*
- `apps/api/src/enxame/config.py:128` — `langfuse_host` sem default, deliberadamente.
- `docker-compose.yml:116-267` — o perfil `tracing` sobe **seis** contêineres: `langfuse-db`
  (postgres:16-alpine), `langfuse-clickhouse` (clickhouse-server:24.3), `langfuse-redis`
  (redis:7 com `--maxmemory-policy noeviction`), `langfuse-minio`, `langfuse-worker`
  (langfuse-worker:3) e `langfuse` (langfuse:3). O comentário no arquivo (linhas 125-133)
  registra a causa: v2 responde 404 em `/api/public/otel/v1/traces`, e o SDK 2.x é impossível
  porque importa `langchain.callbacks.base`, removido no langchain 1.x.

**Superfície de código que fala Langfuse** (para dimensionar qualquer troca), excluindo `.venv`:
`apps/api/pyproject.toml`, `apps/api/src/enxame/adapters/tracing.py`,
`apps/api/src/enxame/adapters/langgraph_runtime.py`, `apps/api/src/enxame/config.py`,
`apps/api/src/enxame/tasks/runs.py`, `apps/api/tests/unit/test_tracing.py`, `apps/api/uv.lock`,
`.env`, `.env.example`, `docker-compose.yml`, `README.md`, `docs/adr/0001-*.md` e três planos em
`docs/superpowers/plans/`.

**Nota de versão que o ticket não previa:** o servidor Langfuse já está em **v4**, lançado em
**2026-08-17** ([changelog](https://langfuse.com/changelog/2026-08-17-langfuse-v4)). O v4 exige
**ClickHouse >= 25.12** (26.4 recomendado), contra **>= 24.3** do v3
([ClickHouse self-hosted](https://langfuse.com/self-hosting/deployment/infrastructure/clickhouse)).
O compose do repo fixa `clickhouse-server:24.3` e `langfuse:3` — coerente com v3, mas já um
degrau atrás do upstream. O guia de migração
([v3→v4](https://langfuse.com/self-hosting/upgrade/upgrade-guides/upgrade-v3-to-v4)) diz que o
ClickHouse pode ser atualizado primeiro, ainda sob o v3: *"Langfuse v3 releases are fully
compatible with current ClickHouse versions"*. **NÃO CONFIRMADO:** a data de fim de suporte do
v3 — nenhuma página consultada declara EOL.

---

## 1. Langfuse Cloud

Fonte: [langfuse.com/pricing](https://langfuse.com/pricing) (lido 2026-09-07).

| Plano | Preço | Unidades incluídas/mês | Retenção | Usuários |
|---|---|---|---|---|
| **Hobby** | **US$ 0** | **50.000** | **30 dias** | 2 |
| Core | US$ 29/mês | 100.000 | 90 dias | — |
| Pro | US$ 199/mês | 100.000 | 3 anos | — |
| Enterprise | US$ 2.499/mês | 100.000 | 3 anos | — |

- Hobby: *"No credit card required. Great for hobby projects and POCs"*, suporte só por
  comunidade/GitHub.
- Excedente em todos os planos pagos: **US$ 8 por 100k unidades**, caindo para US$ 7 (1M–10M),
  US$ 6,50 (10M–50M) e US$ 6 (50M+).
- Add-on Teams (SSO/RBAC) no Pro: **US$ 300/mês**.
- **NÃO CONFIRMADO:** o que acontece ao estourar 50k unidades no Hobby (bloqueio de ingestão
  vs. cobrança). A página de pricing não diz.

### O que é uma "unidade"

Fonte: [Billable Units](https://langfuse.com/docs/administration/billable-units).

> Unidades = contagem de **traces** + contagem de **observations** + contagem de **scores**.

Conta qualquer trace/observation/score armazenado, inclusive os criados pelo próprio Langfuse
(LLM-as-a-Judge, filas de anotação, experimentos) — não só os enviados pela aplicação.

**Aritmética minha, não do fornecedor:** uma run de um grafo LangGraph com ~10–40 observations
(um span por nó + uma generation por chamada de modelo + eventos de ferramenta) consome
~11–41 unidades. Os 50k do Hobby dão, por essa conta, algo entre **~1.200 e ~4.500 runs/mês**.
Não achei número oficial de observations por run do LangChain CallbackHandler — trate como
estimativa a validar medindo.

### Região dos dados

Fonte: [Cloud data regions](https://langfuse.com/faq/all/cloud-data-regions) e
[Security](https://langfuse.com/security).

- **US** — AWS `us-west-2` (Oregon)
- **EU** — AWS `eu-west-1` (Irlanda)
- **JP** — AWS `ap-northeast-1` (Tóquio)
- **HIPAA** — AWS `us-west-2`, só no Enterprise

> *"All data, user accounts, and infrastructure are completely separated between the regions."*
> Trocar de região exige **criar conta nova e migrar os dados**.

**Não existe região no Brasil nem na América do Sul.** Para o argumento de LGPD do
`docs/adr/0001`, isso significa transferência internacional em qualquer plano de Cloud.

A infraestrutura roda *"on AWS infrastructure, partly managed by ClickHouse"*. A página
[/security](https://langfuse.com/security) afirma: *"Langfuse is GDPR compliant"*, *"You can
enter into a DPA with Langfuse"*, e cobertura por *"SOC 2 Type II and ISO 27001 audits"*. Os
contatos de privacidade/segurança listados nessa página são **privacy@clickhouse.com** e
**security@clickhouse.com** — o operador do dado, na prática, aparece como ClickHouse.
**NÃO CONFIRMADO:** lista de subprocessadores (a página não a publica; diz para pedir).

### Retenção configurável

Fonte: [Data retention](https://langfuse.com/docs/administration/data-retention).

- Configurável por projeto, **mínimo de 3 dias**.
- Janela por plano: *"Hobby: 30 days, Core: 90 days, Pro and Enterprise: 3 years."*
- **Em self-hosted, "data is stored indefinitely by default"**.

---

## 2. Self-hosted — requisitos oficiais do conjunto v3

### 2.1 Requisitos mínimos publicados, por componente

Fonte: [Scaling → minimum infrastructure requirements](https://langfuse.com/self-hosting/configuration/scaling).

| Componente | Mínimo declarado |
|---|---|
| Langfuse Web | 2 CPU, 4 GiB |
| Langfuse Worker | 2 CPU, 4 GiB |
| PostgreSQL | 2 CPU, 4 GiB |
| Redis/Valkey | 1 CPU, 1,5 GiB |
| **ClickHouse** | **2 CPU, 8 GiB** |
| Blob storage | serverless (S3 ou compatível) **ou** MinIO (2 CPU, 4 GiB) |

**Soma com MinIO: 11 vCPU e 25,5 GiB.** Soma trocando MinIO por GCS: **9 vCPU e 21,5 GiB.**

### 2.2 O número prático, para uma máquina só

Fonte: [Docker Compose deployment](https://langfuse.com/self-hosting/deployment/docker-compose).

> *"at least 4 cores and 16 GiB of memory, e.g. a t3.xlarge on AWS"* — e **100 GiB** de disco.

E o aviso: *"The docker compose setup lacks high-availability, scaling capabilities, and backup
functionality."* Para produção com HA, a doc manda ir de Kubernetes.

Há, portanto, **duas** cifras oficiais que não batem entre si: 25,5 GiB somando a tabela de
mínimos por componente, e 16 GiB na página do docker-compose. A segunda é a que descreve
exatamente a topologia do `docker-compose.yml` deste repo.

### 2.3 ClickHouse é obrigatório, e não tem substituto

Fonte: [ClickHouse (self-hosted)](https://langfuse.com/self-hosting/deployment/infrastructure/clickhouse).

> *"Yes, ClickHouse is currently a required component for self-hosting Langfuse. There is no
> alternative OLAP database supported at this time."*
> *"All self-hosted deployments must include a ClickHouse instance."*
> *"Langfuse cannot be self-hosted without using ClickHouse as the main storage solution for
> traces, observations, and scores."*

Sizing de ClickHouse na doc do Langfuse (setup mínimo de produção em Helm): **2 CPU de request,
8 GiB de memória de request, limite de 16 GiB, 100 GiB de disco, 3 réplicas + 3 keepers.** A doc
diz também: *"ClickHouse is CPU and memory intensive for analytical and highly concurrent
requests"* e *"the chart defaults are sized for local experimentation"*.

Da doc do **próprio ClickHouse** ([Usage recommendations](https://clickhouse.com/docs/operations/tips)):

> *"The recommended amount of RAM is 32 GB or more"*
> *"You can use ClickHouse in a system with a small amount of RAM (as low as **2 GB**), but these
> setups require additional tuning and can only ingest at a low rate."*

### 2.4 e2-micro do always-free: **não comporta**. Confirmado.

Especificação da máquina, da doc do Compute Engine
([General-purpose machine family](https://docs.cloud.google.com/compute/docs/general-purpose-machines),
tabela E2 shared-core, extraída do HTML da página em 2026-09-07):

| Tipo | vCPU faturado | Memória |
|---|---|---|
| `e2-micro` | 0,25 (2 vCPU expostos ao SO) | **1 GB** |
| `e2-small` | 0,5 | 2 GB |
| `e2-medium` | 1 | 4 GB |
| `e2-standard-2` | 2 | 8 GB |
| `e2-standard-4` | 4 | 16 GB |

O always-free do GCP ([Free cloud features](https://docs.cloud.google.com/free/docs/free-cloud-features)):

> *"1 non-preemptible `e2-micro` VM instance per month in one of the following US regions:
> Oregon: `us-west1`. Iowa: `us-central1`. South Carolina: `us-east1`."*
> mais *"30 GB-months standard persistent disk"* e *"1 GB of outbound data transfer from North
> America ... per month"*.

**Veredito, com todas as letras:** `e2-micro` tem **1 GB de RAM**. O mínimo publicado só para o
contêiner do ClickHouse é **8 GiB**; a soma do conjunto é **25,5 GiB**; a recomendação da própria
página de docker-compose é **16 GiB**. A VM gratuita entrega **1/8 do mínimo de um componente** e
**~1/25 do conjunto**. Nem com o tuning agressivo que a doc do ClickHouse admite ("as low as
2 GB") o conjunto cabe — e os 2 GB seriam do ClickHouse sozinho, sem Postgres, Redis, MinIO,
web e worker. Além disso, o disco gratuito é de 30 GB contra os 100 GiB recomendados, e as três
regiões elegíveis são **todas nos EUA** — o que reintroduz a questão de transferência
internacional mesmo no cenário "self-hosted".

### 2.5 Custo da menor VM que comporta de verdade

Preços obtidos da **Cloud Billing Catalog API** do Google (serviço Compute Engine
`6F81-5844-456A`), consultada com credencial do operador em 2026-09-07. Os SKUs retornados
carregam `effectiveTime: 2026-09-06T07:00:00Z`. Endpoint:
`https://cloudbilling.googleapis.com/v1/services/6F81-5844-456A/skus`.

SKUs on-demand lidos:

| SKU | Região | Preço |
|---|---|---|
| E2 Instance Core running in Americas | `us-central1` | US$ 0,02181159 / vCPU·h |
| E2 Instance Ram running in Americas | `us-central1` | US$ 0,00292353 / GiB·h |
| E2 Instance Core running in Sao Paulo | `southamerica-east1` | US$ 0,03462420 / vCPU·h |
| E2 Instance Ram running in Sao Paulo | `southamerica-east1` | US$ 0,00464025 / GiB·h |
| Balanced PD Capacity | `us-central1` | US$ 0,10 / GiB·mês |
| Balanced PD Capacity in Sao Paulo | `southamerica-east1` | US$ 0,15 / GiB·mês |
| Storage PD Capacity (standard) | `us-central1` | US$ 0,04 / GiB·mês |
| Storage PD Capacity in Sao Paulo | `southamerica-east1` | US$ 0,06 / GiB·mês |
| External IP Charge on a Standard VM | global | US$ 0,005 / h (**US$ 3,65/mês**) |

A série E2 **não recebe desconto por uso sustentado**, então o valor de tabela vale integralmente
(doc do Compute Engine, seção *E2 Limitations*: *"The E2 machine series doesn't offer sustained
use discounts (SUDs); however, it provides consistently low on-demand and committed-use
pricing."*). Cálculo a 730 h/mês, **feito por mim** a partir dos SKUs acima:

| Máquina | vCPU / RAM | us-central1 (Iowa) | southamerica-east1 (SP) |
|---|---|---|---|
| e2-micro | 0,25 / 1 GB | US$ 6,11/mês | — |
| e2-small | 0,5 / 2 GB | US$ 12,23/mês | — |
| e2-medium | 1 / 4 GB | US$ 24,46/mês | US$ 38,83/mês |
| e2-standard-2 | 2 / 8 GB | US$ 48,92/mês | US$ 77,65/mês |
| **e2-standard-4** | **4 / 16 GB** | **US$ 97,84/mês** | **US$ 155,30/mês** |
| e2-standard-8 | 8 / 32 GB | US$ 195,67/mês | US$ 310,60/mês |

**Menor VM que atende à recomendação oficial do docker-compose (4 cores / 16 GiB) =
`e2-standard-4`.** Custo total, somando disco e IP externo:

| Item | us-central1 | southamerica-east1 |
|---|---|---|
| e2-standard-4 (730 h) | US$ 97,84 | US$ 155,30 |
| Balanced PD 100 GiB | US$ 10,00 | US$ 15,00 |
| IPv4 externo | US$ 3,65 | US$ 3,65 |
| **Total** | **≈ US$ 111,49/mês** | **≈ US$ 173,95/mês** |

Trocando o disco Balanced por Standard PD (100 GiB): US$ 4,00 e US$ 6,00 — total US$ 105,49 e
US$ 164,95. ClickHouse em disco standard é escolha ruim, mas o número está aqui.

Se em vez do "4 cores / 16 GiB" pragmático você quiser a soma literal da tabela de mínimos
(11 vCPU / 25,5 GiB), o degrau é `e2-standard-8`: **US$ 195,67/mês** em Iowa,
**US$ 310,60/mês** em São Paulo, antes de disco e IP.

Nada foi verificado sobre custo de egress específico deste tráfego. **NÃO CONFIRMADO:** o custo
de egress de um deploy real (depende do volume, que ninguém mediu).

---

## 3. ClickHouse escala a zero?

**Auto-hospedado (o caso do `docker-compose.yml`): não. Não escala a zero, ponto.**

O `clickhouse/clickhouse-server` é um processo servidor de longa duração; a doc de auto-hospedagem
do Langfuse exige *"a ClickHouse instance"* presente em todo deployment, e nenhuma página
consultada oferece modo sob demanda, hibernação ou start-on-request para o ClickHouse OSS. Numa
VM do Compute Engine isso significa **730 h/mês faturadas, com ou sem tráfego**. Somados os outros
cinco contêineres, que também precisam estar de pé para aceitar ingestão a qualquer momento, o
tracing vira uma **linha de custo fixo de ~US$ 100–175/mês** num deploy que, fora isso, tende a
zero em repouso. Isso é exatamente o risco que o ticket antecipou.

**ClickHouse Cloud (gerenciado): sim, existe idling — com asteriscos.**

- [Página de pricing da ClickHouse](https://clickhouse.com/pricing): *"We automatically scale
  unused resources down to zero so that you don't pay for idle services."*
- [Automatic idling](https://clickhouse.com/docs/products/cloud/features/autoscaling/idling):
  *"Automatic idling reduces the cost of your service, as you're not billed for compute resources
  when the service is paused."* Configurado na página de Settings, *"whether or not to allow
  automatic idling of your service when it is inactive for a certain duration"*. Timeouts se
  adaptam ao tempo de inicialização, *"ranging from the customer-configured default up to 1 hour
  maximum"*. Durante o idle o serviço *"suspends refreshes of refreshable materialized views,
  consumption from S3Queue, and scheduling of new merges"*.
- [Cloud tiers](https://clickhouse.com/docs/cloud/manage/cloud-tiers) sobre o Basic:
  *"Cost-effective option that supports single-replica deployments. Ideal for departmental use
  cases with smaller data volumes that don't have hard reliability guarantees."* — 8–12 GiB de
  memória total, máximo de **1 TB por serviço**, backup a cada 24 h retido por 1 dia, e
  *"Services in the basic tier are meant to be fixed in size and don't allow scaling, both
  automatic and manual."*
- [Billing overview](https://clickhouse.com/docs/cloud/manage/billing/overview): compute medido
  por minuto *"in 8G RAM increments"*; **Basic a partir de US$ 66,52/mês** (AWS `us-east-1`),
  mínimo de 1 réplica × 8 GiB / 2 vCPU; **Scale a partir de US$ 499,38/mês** (mínimo 2 réplicas).
  E: *"Basic tier services default to pausing after inactivity."*

**Tensão nas fontes, registrada:** a página de tiers diz que o Basic é "fixed in size and don't
allow scaling"; a de billing diz que o Basic "default to pausing after inactivity". Meu
entendimento é que *scaling* (mudar tamanho/réplicas) e *idling* (pausar por inatividade) são
coisas diferentes e o Basic tem a segunda, não a primeira — mas **NÃO CONFIRMADO** numa única
frase oficial que diga "o tier Basic suporta idling". Também **NÃO CONFIRMADO**: o valor default
do idle timeout, e se o **armazenamento continua sendo faturado** durante o idle (a doc de
billing separa storage de compute e cobra storage à parte, o que implica que sim, mas nenhuma
frase afirma isso explicitamente).

**Asterisco que mata boa parte do ganho:** mesmo com ClickHouse Cloud ocioso, `langfuse-web` e
`langfuse-worker` (2 CPU / 4 GiB cada, pelo mínimo declarado) **precisam continuar rodando** para
receber OTLP, além de Postgres e Redis. O idling do ClickHouse não zera o custo do conjunto — zera
o custo de um dos seis.

---

## 4. Existe configuração v3 reduzida oficialmente suportada?

Resumindo o que a doc oficial permite tirar do compose de seis contêineres:

| Peça | Pode sair? | Fonte |
|---|---|---|
| **ClickHouse** | **Não.** Sem substituto, sem modo embarcado. | [ClickHouse self-hosted](https://langfuse.com/self-hosting/deployment/infrastructure/clickhouse) |
| **MinIO** | **Sim** — trocável por GCS (integração nativa), S3, Azure Blob, R2. | [Blob storage](https://langfuse.com/self-hosting/deployment/infrastructure/blobstorage) |
| **Blob storage em si** | **Não.** *"Langfuse needs an S3 bucket to upload raw event information. The following environment variables are mandatory for every deployment."* | idem |
| **Redis/Valkey** | **Não como componente** — trocável por gerenciado (Memorystore/ElastiCache/Azure Cache). *"At least version 7 is required and the instance must have `maxmemory-policy=noeviction` configured."* | [Cache](https://langfuse.com/self-hosting/deployment/infrastructure/cache) |
| **Postgres próprio** | Trocável por Postgres gerenciado; segue obrigatório. | [Self-host overview](https://langfuse.com/self-hosting) |
| **Web + Worker** | Dois contêineres, ambos obrigatórios. | [Containers](https://langfuse.com/self-hosting/deployment/infrastructure/containers) |

**A única redução real de contagem de contêineres é o MinIO → GCS.** Envs da integração nativa:

```
LANGFUSE_USE_GOOGLE_CLOUD_STORAGE=true
LANGFUSE_S3_EVENT_UPLOAD_BUCKET=langfuse
LANGFUSE_GOOGLE_CLOUD_STORAGE_CREDENTIALS=<json-credentials OU caminho-para-credentials.json>
LANGFUSE_S3_EVENT_UPLOAD_PREFIX=events/
```

A doc recomenda a integração nativa em vez do modo de interoperabilidade S3 do GCS: *"For Google
Cloud Storage, we recommend the native integration; the S3 interoperability mode has known
limitations"* — *"GCS does not implement all functions of the S3 API. We are aware of issues
around DeleteObject requests that may cause errors."*

Isso levaria o compose de **6 para 5 contêineres** e a soma de mínimos de 25,5 GiB para
**21,5 GiB** — ainda muito acima de qualquer VM barata. **Não existe modo "lite", nem contêiner
único, nem ClickHouse embarcado.**

### Armadilha de licença no self-hosted: retenção é feature paga

Fontes: [Self-hosted pricing](https://langfuse.com/pricing-self-host) e
[License key](https://langfuse.com/self-hosting/license-key).

O core é MIT e *"Self-host all core Langfuse features for free without any limitations"*,
"Unlimited units / usage", sem limite de usuários ou projetos. Mas as features atrás de license
key incluem, textualmente: *"Project-level RBAC Roles, Protected Prompt Labels, **Data Retention
Policies**, Audit Logs, Server-Side Data Masking, UI Customization, Organization Creators, Org
Management API and SCIM, Instance Management API"*.

Cruzando com a doc de retenção — *"On self-hosted instances, data is stored indefinitely by
default"* — o resultado é: **no self-hosted OSS o disco cresce para sempre e a política de
retenção é feature Enterprise (preço "Custom Pricing", não publicado)**. Isso interage
diretamente com o item aberto do `map.md` sobre "backup e retenção do banco", e com os 100 GiB de
disco recomendados. **NÃO CONFIRMADO:** o preço do Self-Hosted Enterprise (a página só diz
"Custom Pricing" e que *"Langfuse pricing is additive to your ClickHouse commercial plan"*).

---

## 5. Alternativas que falam OTLP

### 5.1 O ponto técnico primeiro: o SDK 4.x é portável, mas não para longe do servidor Langfuse

Fontes: [SDK overview](https://langfuse.com/docs/observability/sdk/python/overview),
[Advanced features](https://langfuse.com/docs/observability/sdk/python/advanced-usage),
[Integrating with an existing OTel setup](https://langfuse.com/faq/all/existing-otel-setup).

O que a doc confirma:

- O SDK é OTel: *"Based on OpenTelemetry, so you can use any OTEL-based instrumentation library
  for your LLM stack."*
- Por padrão o Langfuse **anexa seu span processor ao TracerProvider global**, o mesmo que outras
  ferramentas OTel usam.
- Vários processors coexistem, e a doc desenha exatamente isso:
  `LangfuseSpanProcessor → Langfuse`, `SentrySpanProcessor → Sentry`,
  `OTLPExporter → Datadog/etc.`
- Consequência declarada: *"All spans go to all destinations"* quando o Langfuse usa o provider
  global com outros exporters anexados.
- Para isolar, `Langfuse(tracer_provider=...)` com um provider próprio — com a ressalva:
  *"Isolated TracerProviders still share OTEL context. Some spans may appear orphaned if their
  parent was created by a different provider."*

**O que isso significa para o `enxame`:** dá para manter `langfuse.langchain.CallbackHandler`
como instrumentação e mandar os mesmos spans **também** para um backend OTLP qualquer, anexando
um `OTLPSpanExporter` ao provider global. **NÃO CONFIRMADO, e é a pergunta que decide tudo:**
se `Langfuse(...)` funciona **sem** um servidor Langfuse alcançável. O construtor exige
`public_key`/`secret_key`/`host` (é o que `tracing.py:72-76` passa), e nada na doc descreve um
modo "só instrumentação, sem exportar para Langfuse". Isso é verificável em ~30 minutos de
protótipo e vale fazer antes de qualquer decisão que dependa disso.

### 5.2 Opções, com preço

| Opção | Fala OTLP | Free tier | Retenção free | Primeiro pago | Onde os dados ficam |
|---|---|---|---|---|---|
| **Langfuse Cloud Hobby** | sim (nativo) | 50k unidades/mês, 2 usuários | 30 dias | Core US$ 29/mês (100k) | AWS us-west-2 / eu-west-1 / ap-northeast-1 |
| **Arize Phoenix (self-host)** | sim — coletor OTLP HTTP :6006 e gRPC :4317 | OSS, **um contêiner** (`arizephoenix/phoenix`) + SQLite ou Postgres ≥14 | indefinida (é seu disco) | — | onde você rodar |
| **Arize AX (SaaS)** | sim | **25k spans/mês**, 10 issues | **15 dias** | AX Pro **US$ 50/mês** (50k spans) | NÃO CONFIRMADO |
| **Grafana Cloud** | sim (Tempo) | **50 GB de traces/mês** | **14 dias** | Pro US$ 19/mês de plataforma + US$ 0,40/GB write, US$ 0,10/GB retain, US$ 0,05/GB process | NÃO CONFIRMADO (há região no Brasil na oferta Grafana Cloud, não verificado) |
| **Honeycomb** | sim | **20M eventos/mês** | NÃO CONFIRMADO (a página de pricing não declara) | Pro **a partir de US$ 150/mês** (750M eventos) | NÃO CONFIRMADO |

Fontes: [Arize Phoenix docker self-hosting](https://arize.com/docs/phoenix/self-hosting/deployment-options/docker),
[Arize pricing](https://arize.com/pricing/), [Grafana pricing](https://grafana.com/pricing/),
[Honeycomb pricing](https://www.honeycomb.io/pricing).

**Nota de leitura importante sobre as três últimas linhas:** Grafana Tempo e Honeycomb são
backends de tracing distribuído genérico. Eles recebem os spans, mas **não respondem a pergunta
que `adapters/tracing.py:5-8` diz ser o motivo de o módulo existir** — *"how runs compare —
latency per node, cost per agent over weeks, what the prompt looked like on the runs that went
well against the ones that did not"*. Custo por agente ao longo de semanas depende de o backend
entender tokens e preço de modelo, o que o Langfuse faz
([Token & cost tracking](https://langfuse.com/docs/observability/features/token-and-cost-tracking))
e um backend de APM genérico não faz sem trabalho de dashboard. Arize Phoenix e Arize AX **são**
ferramentas de LLM observability e respondem a essa pergunta.

### 5.3 Custo de trocar o SDK

O caso mais barato de troca é **Arize Phoenix self-hosted**: um contêiner contra seis, sem
ClickHouse, sem Redis, sem blob store, sem Postgres obrigatório (SQLite serve). Mas Phoenix não
consome o `CallbackHandler` do Langfuse; consome instrumentação OpenInference
(`openinference-instrumentation-langchain`), que é um *instrumentor* OTel de processo, não uma
lista de callbacks passada para `astream`.

O que isso custa, concretamente, olhando o código:

1. `apps/api/src/enxame/adapters/tracing.py` (83 linhas) muda de forma: `build_callbacks()`
   passaria a devolver sempre `[]` e a instrumentação viraria uma chamada única na composition
   root. Isso quebra a assimetria que o docstring do módulo defende (linhas 20-23: *"Failure here
   is never a failed run"*) — um instrumentor global é mais difícil de embrulhar num `try` por
   run que uma lista de callbacks.
2. `apps/api/src/enxame/config.py:132-134` — três campos `langfuse_*` viram outros campos.
3. `apps/api/src/enxame/adapters/langgraph_runtime.py:301` e
   `apps/api/src/enxame/tasks/runs.py:110` — comentários e o ponto onde os callbacks entram.
4. `apps/api/tests/unit/test_tracing.py` — reescrito.
5. `apps/api/pyproject.toml:44` + `uv.lock` — troca de dependência.
6. `.env`, `.env.example`, `docker-compose.yml` (seis serviços viram um), `README.md`,
   `docs/adr/0001-*.md` e três planos em `docs/superpowers/plans/` mencionam Langfuse por nome.

Ou seja: **6 arquivos de código/teste, 3 de configuração, e ~6 de documentação**. Não é grande em
linhas; é grande em documentos que afirmam "Langfuse" como decisão tomada (D12 da spec).

**NÃO CONFIRMADO:** requisitos mínimos de CPU/RAM do Phoenix — a doc de self-hosting não publica
número. Sem isso não dá para afirmar que ele cabe numa `e2-micro`, por mais provável que pareça.

---

## 6. Região e retenção, lado a lado

| Opção | Região dos dados | Retenção |
|---|---|---|
| Langfuse Cloud Hobby | EUA (Oregon), UE (Irlanda) ou Japão — **nenhuma no Brasil** | 30 dias, fixa pelo plano; mínimo configurável 3 dias |
| Langfuse Cloud Core (US$ 29) | idem | 90 dias |
| Langfuse Cloud Pro (US$ 199) | idem | 3 anos |
| Self-host GCE `us-central1` | EUA (Iowa) | **indefinida**; política de retenção exige license key Enterprise |
| Self-host GCE `southamerica-east1` | **Brasil (São Paulo)** | idem |
| Self-host na `e2-micro` gratuita | EUA apenas (`us-west1`/`us-central1`/`us-east1`) | irrelevante — não comporta o conjunto |
| ClickHouse Cloud Basic (só o ClickHouse) | escolhida na criação do serviço; NÃO CONFIRMADO se há SP | backup 24 h retido por 1 dia; máx. 1 TB |
| Arize AX free | NÃO CONFIRMADO | 15 dias |
| Grafana Cloud free | NÃO CONFIRMADO | 14 dias |
| Honeycomb free | NÃO CONFIRMADO | NÃO CONFIRMADO |
| Phoenix self-hosted | onde você rodar | seu disco, sua política |

O comentário de `tracing.py:15-18` (*"nothing leaves the operator's machine without them choosing
it"*) e o argumento de LGPD do `docs/adr/0001` colidem com **toda** linha "Cloud" da tabela: não
há região brasileira em nenhuma delas. A única opção que mantém o dado no Brasil é self-host em
`southamerica-east1`, a **US$ 173,95/mês** pelo cálculo da seção 2.5.

---

## 7. O que ficou sem confirmar

1. Comportamento do Hobby ao estourar 50k unidades (bloqueia ou cobra).
2. Uma frase oficial única dizendo que o tier **Basic** do ClickHouse Cloud suporta idling; o
   default do idle timeout; e se storage segue faturado durante o idle.
3. Preço do Langfuse Self-Hosted Enterprise (só "Custom Pricing").
4. Data de EOL do Langfuse v3.
5. Requisitos mínimos de CPU/RAM do Arize Phoenix.
6. Regiões de dados de Arize AX, Grafana Cloud e Honeycomb; retenção do free do Honeycomb.
7. Se `Langfuse(...)` do SDK 4.x opera sem um servidor Langfuse alcançável — **a pergunta que
   decide se a seção 5.1 é uma saída real ou não**. Verificável por protótipo.
8. Custo de egress de um deploy real (depende de volume não medido).
9. Número real de observations por run deste sistema — sem ele, a conta de "quantas runs cabem em
   50k unidades" é estimativa minha, não fato.

---

## Fontes

Todas lidas em **2026-09-07**.

**Langfuse**
- https://langfuse.com/pricing
- https://langfuse.com/pricing-self-host
- https://langfuse.com/docs/administration/billable-units
- https://langfuse.com/docs/administration/data-retention
- https://langfuse.com/faq/all/cloud-data-regions
- https://langfuse.com/security
- https://langfuse.com/self-hosting
- https://langfuse.com/self-hosting/deployment/docker-compose
- https://langfuse.com/self-hosting/configuration/scaling
- https://langfuse.com/self-hosting/deployment/infrastructure/containers
- https://langfuse.com/self-hosting/deployment/infrastructure/clickhouse
- https://langfuse.com/self-hosting/deployment/infrastructure/blobstorage
- https://langfuse.com/self-hosting/deployment/infrastructure/cache
- https://langfuse.com/self-hosting/license-key
- https://langfuse.com/self-hosting/upgrade/upgrade-guides/upgrade-v3-to-v4
- https://langfuse.com/changelog/2026-08-17-langfuse-v4
- https://langfuse.com/docs/observability/sdk/python/overview
- https://langfuse.com/docs/observability/sdk/python/advanced-usage
- https://langfuse.com/faq/all/existing-otel-setup
- https://langfuse.com/docs/observability/features/token-and-cost-tracking

**ClickHouse**
- https://clickhouse.com/docs/operations/tips
- https://clickhouse.com/pricing
- https://clickhouse.com/docs/cloud/manage/billing/overview
- https://clickhouse.com/docs/cloud/manage/cloud-tiers
- https://clickhouse.com/docs/products/cloud/features/autoscaling/idling
- https://clickhouse.com/docs/cloud/manage/jan-2025-faq/scaling

**Google Cloud**
- https://docs.cloud.google.com/free/docs/free-cloud-features
- https://docs.cloud.google.com/compute/docs/general-purpose-machines
- Cloud Billing Catalog API, serviço `6F81-5844-456A` (Compute Engine):
  `https://cloudbilling.googleapis.com/v1/services/6F81-5844-456A/skus` — SKUs com
  `effectiveTime: 2026-09-06T07:00:00Z`

**Alternativas**
- https://arize.com/pricing/
- https://arize.com/docs/phoenix/self-hosting/deployment-options/docker
- https://grafana.com/pricing/
- https://www.honeycomb.io/pricing

**Código do repositório**
- `docker-compose.yml`
- `apps/api/pyproject.toml`
- `apps/api/src/enxame/adapters/tracing.py`
- `apps/api/src/enxame/config.py`
