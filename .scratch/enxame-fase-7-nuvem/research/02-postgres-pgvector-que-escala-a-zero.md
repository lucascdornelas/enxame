# 02 — Postgres com pgvector que escala a zero

**Ticket:** `.scratch/enxame-fase-7-nuvem/issues/02-postgres-pgvector-que-escala-a-zero.md`
**Data de leitura de todas as fontes:** 2026-09-07
**Escopo:** levantamento de fatos. **Não há recomendação aqui** — o ticket pede fatos comparáveis.

Preços em USD, região **Iowa (us-central1)** quando a fonte é o Google (é o padrão do seletor da
página) e sem descontos de uso comprometido. Onde converto hora → mês uso **730 h/mês** e digo
que a conta é minha, não da fonte.

---

## 0. O que o código impõe (confirmado, não presumido)

Antes de comparar fornecedores, o que este repositório já decidiu:

- **pgvector é obrigatório.** `docker-compose.yml:10` usa `image: pgvector/pgvector:pg16`, e
  `apps/api/alembic/versions/0003_knowledge.py` abre com `op.execute("CREATE EXTENSION IF NOT
  EXISTS vector")` antes de criar `chunks_384/768/1536` com colunas `Vector(n)` e índices HNSW.
  Sem a extensão, a migration 0003 falha e as 0004–0006 não rodam.
- **São 6 migrations Alembic**, `0001_initial` a `0006_subagents`
  (`apps/api/alembic/versions/`). A 0003 é a única que exige privilégio de extensão.
- **`database_url` é obrigatório e sem default** — `apps/api/src/enxame/config.py:38`
  (`database_url: str`).
- **O driver é asyncpg**, via `create_async_engine(...)` em
  `apps/api/src/enxame/db/base.py:18`, com `pool_pre_ping=True` e **nenhum** `pool_size`,
  `max_overflow`, `connect_args` ou `poolclass` configurado. Versões instaladas no venv do
  repo: SQLAlchemy **2.0.51**, asyncpg **0.31.0**.
- **O pool default do SQLAlchemy é 5 + 10 de overflow** — `sqlalchemy/pool/impl.py:75-76`
  (`pool_size: int = 5, max_overflow: int = 10`). Ou seja: **até 15 conexões por processo**.
- **O `tick` toca o banco de minuto em minuto.** `apps/api/src/enxame/tasks/beat.py`, função
  `_tick()`: abre `get_session_factory()()` e executa `run_due_schedules`,
  `sweep_orphan_runs` e `sweep_stuck_documents` na mesma sessão; o comentário do próprio
  arquivo diz *"This runs 1,440 times a day"*. E o `finally` chama `dispose_engine()`, então
  **cada tick abre uma conexão TCP+TLS nova** — não reaproveita a anterior.

Esse último ponto é o que decide metade da comparação, e está tratado na §6.

---

## 1. Cloud SQL para PostgreSQL (Google Cloud)

### 1.1 pgvector

Fonte: [Cloud SQL — Configure PostgreSQL extensions](https://docs.cloud.google.com/sql/docs/postgres/extensions)
(lido 2026-09-07).

> **pgvector** — An open-source extension for storing and searching vector embeddings in
> PostgreSQL databases. **"PostgreSQL versions 13 and later support version 0.8.5**, PostgreSQL
> version 12 supports up to version 0.7.4, and PostgreSQL version 11 supports up to version
> 0.5.1."

Privilégio, da mesma página, seção *Requirement for superuser privileges*:

> "In Cloud SQL, extensions can only be created by users that are part of the
> `cloudsqlsuperuser` role. When you create a new PostgreSQL instance, the default `postgres`
> user is created for you (although you must set the user's password). The default `postgres`
> user is part of the `cloudsqlsuperuser` role."

**Leitura:** pgvector 0.8.5 em PG 13+, e o `CREATE EXTENSION` da migration 0003 funciona desde
que a migration rode como `postgres` (ou outro membro de `cloudsqlsuperuser`) — não como o
usuário de aplicação, se houver um separado. Nenhuma flag de instância é exigida para pgvector
(a página lista flags obrigatórias para outras extensões, como `pglogical`, e não para essa).

### 1.2 Custo com o banco ocioso

**Não existe suspensão automática.** A instância é cobrada por segundo enquanto estiver com
*activation policy* `ALWAYS`
([Cloud SQL pricing](https://cloud.google.com/sql/pricing), seção *Instance pricing*, lida
2026-09-07):

> "Instance pricing is charged for every second that the instance is running (the activation
> policy is set to `ALWAYS`)."

Existe **parada manual**, e ela não é gratuita
([Start, stop, and restart instances](https://docs.cloud.google.com/sql/docs/postgres/start-stop-restart-instance),
lido 2026-09-07):

> "Stopping an instance suspends instance charges. The instance data is unaffected, and
> **charges for storage and IP addresses continue to apply**."

E uma instância parada **não acorda sozinha ao receber conexão** — é preciso um
`instances.patch`/`start` explícito. A página de start/stop não descreve nenhum despertar
por tráfego. *(Não encontrei na doc nenhuma menção a restart automático após N dias de
instância parada; não confirmado nos dois sentidos.)*

**Custo ocioso ≈ custo cheio.** É o modelo "instância sempre ligada" que o ticket previu.

### 1.3 Custo do menor tier utilizável

Da tabela *Instance pricing* (Iowa/us-central1, lida 2026-09-07):

| Machine type | vCPU | RAM | Preço |
|---|---|---|---|
| `db-f1-micro` | Shared | 0,6 GiB | **$0,0105 / hora** |
| `db-g1-small` | Shared | 1,7 GiB | **$0,035 / hora** |
| HA `db-f1-micro` | Shared | 0,6 GiB | $0,021 / hora |
| HA `db-g1-small` | Shared | 1,7 GiB | $0,07 / hora |

Nota da própria página: *"Shared CPU machine types (db-f1-micro and db-g1-small) are not
covered by the Cloud SQL SLA."*

Conta minha, ×730 h: **`db-f1-micro` ≈ $7,67/mês**, **`db-g1-small` ≈ $25,55/mês**.

Menor instância *dedicated-core* na Enterprise edition: 1 vCPU e mínimo de 3,75 GB de memória
([Instance settings](https://docs.cloud.google.com/sql/docs/postgres/instance-settings): *"For
Cloud SQL Enterprise edition: 0.9 GB to 6.5 GB per vCPU (must be a multiple of 256 MB and at
least 3.75 GB)"*), a $0,0413/vCPU-h e $0,007/GiB-h → conta minha: **≈ $49,31/mês**.

**Armazenamento e rede** (mesma página de preços, Iowa):

| Item | Preço da fonte | Conta minha (×730) |
|---|---|---|
| SSD storage capacity | $0,000232877 / GiB-hora | **$0,17 / GiB-mês** |
| HDD storage capacity | $0,000123288 / GiB-hora | $0,09 / GiB-mês |
| Backups (used) | $0,000109589 / GiB-hora | **$0,08 / GiB-mês** |

Egress (mesma página):

> "Compute Engine instances and Cloud SQL cross-region replicas — Within the same region: free
> […] Google Products (except Compute Engine…) — Intra-continental: free; Inter-continental:
> $0.12/GiB […] Internet egress (not using Cloud Interconnect): $0.19/GiB"

Cloud Run → Cloud SQL na mesma região cai em "free" pelos dois caminhos de leitura.

### 1.4 Pooling a partir de serverless

**Não há pooler gerenciado no tier barato.** O Managed Connection Pooling do Cloud SQL exige
Enterprise **Plus**
([Managed Connection Pooling overview](https://docs.cloud.google.com/sql/docs/postgres/managed-connection-pooling),
lido 2026-09-07):

> "Your instance must be a Cloud SQL Enterprise Plus edition instance."

E Enterprise Plus **não tem shared-core**: mínimo de 2 vCPUs, com 8 GB de RAM por vCPU
([Instance settings](https://docs.cloud.google.com/sql/docs/postgres/instance-settings):
*"For Cloud SQL Enterprise Plus edition: 2 to 128 (predefined machine types only)"* e
*"6.75 GB to 8 GB per vCPU. The 6.75 GB to 1 vCPU ratio is for the `db-perf-optimized-N-128`
machine type only. All other machine types have the 8 GB to 1 vCPU ratio."*).

Conta minha, série C4 em Iowa ($0,054/vCPU-h + $0,009/GiB-h): 2 vCPU + 16 GiB = $0,252/h →
**≈ $184/mês** só de compute. **Esse é o preço de entrada do pooler gerenciado do Cloud SQL.**

Modos e portas (mesma página):

> "transaction (default): pools connections at a transaction level." — e session mode como
> alternativa. Portas: 5432 direto, **6432** para o pooler, **3307** via Cloud SQL Auth Proxy.

E — literalmente sobre o nosso driver:

> "If you're using the **asyncpg** database interface library for Managed Connection Pooling
> pooler on port 3307 and 6432, then you must update the `max_prepared_statements` to a value
> larger than 0 to enable support for prepared statements in Managed Connection Pooling
> pooler."

Limitações declaradas do transaction mode: sem `SET`/`RESET`, `LISTEN`, `WITH HOLD CURSOR`,
`PREPARE`/`DEALLOCATE`, tabelas temporárias, `LOAD` e advisory locks de sessão; habilitar
exige restart do banco; exige Cloud SQL Auth Proxy ≥ 2.15.2.

**`max_connections` default por memória**
([Configure database flags](https://docs.cloud.google.com/sql/docs/postgres/flags), lido
2026-09-07):

| Memória da instância | `max_connections` default |
|---|---|
| tiny (~0,5 GB) — `db-f1-micro` | **25** |
| small (~1,7 GB) — `db-g1-small` | **50** |
| de 3,75 GB | 100 |
| de 6 GB | 200 |

Com pool default de 15 por processo (§0), **duas instâncias de Cloud Run + o worker + o beat já
passam de 25**.

### 1.5 Backup

Backups automatizados existem, e o armazenamento deles é **cobrado**: linha *"Backups (used)"*
a $0,000109589/GiB-hora (≈ $0,08/GiB-mês). Não encontrei na página de preços nenhuma franquia
gratuita de backup para Cloud SQL — **não confirmado que exista algum GiB incluso**.

---

## 2. Neon

Aviso de contexto: a documentação atual da Neon já mistura a marca "Lakebase" (a Neon foi
adquirida pela Databricks); as páginas citadas abaixo continuam sob `neon.com/docs`.

### 2.1 pgvector

Fonte: [Neon — Postgres extensions](https://neon.com/docs/extensions/pg-extensions) e
[pgvector](https://neon.com/docs/extensions/pgvector) (lidas 2026-09-07).

- **pgvector 0.8.0** em PostgreSQL **14, 15, 16 e 17**; **0.8.6** em PostgreSQL 18.
- Instalação: `CREATE EXTENSION IF NOT EXISTS vector;` — exatamente o que a migration 0003 faz.
- *"`pgvector` is available on every Neon plan with no add-on or paid tier required."*
- *"The extension is installed per database, not per project, so run this statement once in each
  database where you want to store vectors."*
- A página de extensões marca explicitamente as que exigem intervenção do suporte
  (`pg_repack`) ou credenciais especiais (`postgis_tiger_geocoder`); **pgvector não está entre
  elas**.

### 2.2 Custo com o banco ocioso — o ponto central

Fonte: [Scale to Zero](https://neon.com/docs/introduction/scale-to-zero),
[Neon plans](https://neon.com/docs/introduction/plans),
[Pricing](https://neon.com/pricing) (lidas 2026-09-07).

- **Em quanto tempo suspende:** *"Neon compute scales to zero after an inactive period of
  **5 minutes**."*
- **Configurabilidade:** no Free é fixo em 5 min e não pode ser desligado
  ([Free plan limits](https://neon.com/faqs/free-plan-limits-and-quotas): *"After 5 min
  inactivity, cannot be disabled"*). Em planos pagos pode ser desligado; no Scale é
  configurável *"1 minute to always on"*.
- **Quanto custa suspenso:** a página de preços afirma *"Suspended (scaled-to-zero) compute =
  $0"* e *"no CU-hours accrue while suspended"*. **Storage continua sendo cobrado** ($0,35/GB-mês
  nos planos pagos; 0,5 GB inclusos no Free).
- **Quanto demora para acordar:** a doc diz *"reactivate automatically within a few hundred
  milliseconds"* e a página de benchmark de latência diz *"This activation typically adds a few
  hundred milliseconds of latency."* **Não há p50/p99 publicados** — a Neon só oferece a
  metodologia ("suspenda, conecte, meça") e um dashboard de latência regional. Considere
  "algumas centenas de ms" como número da fonte, não como número medido por nós.
- **Limite de tamanho:** *"Scale to zero is only available for computes up to 16 CU in size."*

### 2.3 Custo do menor tier utilizável

| | Free | Launch | Scale |
|---|---|---|---|
| Mensalidade | $0 | pay-as-you-go, **sem mínimo** | pay-as-you-go, sem mínimo |
| Compute | **100 CU-h / projeto / mês** | $0,106 / CU-h | $0,222 / CU-h |
| Storage | 0,5 GB / projeto | $0,35 / GB-mês | $0,35 / GB-mês |
| Egress | 5 GB / projeto | 500 GB / projeto/mês, depois $0,10/GB | idem |
| Backup / PITR | 6 h, até 1 GB-mês | até 7 dias, $0,20/GB-mês | até 30 dias, $0,20/GB-mês |
| Scale to zero | 5 min, fixo | 5 min, pode desligar | 1 min → always-on |

Menor compute: **0,25 CU**, e *"Each CU allocates approximately 4 GB of RAM"* → 0,25 CU = 1 GB
de RAM ([Manage computes](https://neon.com/docs/manage/computes); autoscaling suporta
*".25 CU to 16 CU"*).

**Free, quando estoura os 100 CU-h:** *"the project's compute is suspended until the next
billing period or until you upgrade. Existing connections drop and new ones can't open."*

**Conta minha, cenário deste projeto (compute nunca suspende — ver §6):** 0,25 CU × 730 h =
**182,5 CU-h/mês**.
- No **Free**, 182,5 > 100 → o projeto seria suspenso por cota por volta do dia 16 do ciclo.
- No **Launch**: 182,5 × $0,106 = **≈ $19,35/mês** de compute, + storage.

Para comparação, um cenário sem tick, com uso real de ~1 h/dia: 30 h × 0,25 CU × $0,106 ≈
**$0,80/mês**. A diferença entre $0,80 e $19,35 é inteiramente o `tick`.

### 2.4 Pooling

Fonte: [Connection pooling](https://neon.com/docs/connect/connection-pooling) (lida
2026-09-07).

- *"Neon uses **PgBouncer** to provide connection pooling, enabling up to 10,000 concurrent
  connections."*
- Modo: *"PgBouncer in **transaction mode** (`pool_mode=transaction`)"*.
- `default_pool_size = 0.9 × max_connections` (numa compute de 1 CU: 377 de 419).
- Endpoint separado: sufixo `-pooler` no host
  (`ep-...-pooler.<região>.aws.neon.tech`).
- **Prepared statements:** *"PgBouncer supports protocol-level prepared statements (as of
  PgBouncer 1.22.0)"*; o que não funciona é o SQL-level: *"SQL-level `PREPARE` and `EXECUTE`
  statements are not supported with PgBouncer."* Ver §5 — asyncpg usa o nível de protocolo, e
  portanto **é o caso suportado**.
- Recomendação da Neon para SQLAlchemy: `pool_recycle` ≤ o valor do scale-to-zero, **ou**
  `pool_pre_ping=True`. O repositório já tem `pool_pre_ping=True`.

### 2.5 Regiões — o ponto que quase ninguém lembra

[Regions](https://neon.com/docs/introduction/regions) (lida 2026-09-07): **8 regiões AWS
ativas e nenhuma região GCP.** As regiões Azure estão *deprecated* (*"You can no longer create
new projects in Azure regions"*). Há **AWS South America (São Paulo) — `aws-sa-east-1`**.

Consequência para um deploy em Cloud Run: **todo tráfego de banco sai da GCP para a AWS pela
internet**, com a latência e o egress que isso implica. (Não medi a latência; e o egress do
lado GCP cai na tarifa de *Internet egress*, não na de intra-região.)

### 2.6 Backup

Incluso, na forma de *history retention* / PITR: 6 h no Free (até 1 GB-mês), até 7 dias no
Launch e 30 dias no Scale, cobrado a $0,20/GB-mês nos planos pagos.

---

## 3. Supabase

### 3.1 pgvector

Fonte: [pgvector: Embeddings and vector similarity](https://supabase.com/docs/guides/database/extensions/pgvector)
(lida 2026-09-07).

Habilitação por dashboard (*Database → Extensions → "vector" → enable*) ou por SQL:

> `create extension vector with schema extensions;`

e a página observa: *"Even though the SQL code is `create extension`, this is the equivalent of
'enabling the extension'."*

**Não confirmado:** a versão do pgvector nem a versão do PostgreSQL usadas pelo Supabase — essa
página não declara nenhuma das duas, e a listagem de extensões que encontrei também não traz
número de versão. Se essa informação for decisiva, é preciso ler direto de uma instância
(`SELECT extversion FROM pg_extension WHERE extname='vector'`).

Detalhe que importa para as migrations: o Supabase instala a extensão no schema `extensions`,
não em `public`. A migration 0003 faz `CREATE EXTENSION IF NOT EXISTS vector` sem `WITH SCHEMA`,
e os modelos usam `Vector(n)` — **se a extensão já existir em `extensions` e esse schema não
estiver no `search_path` do usuário, o tipo `vector` não resolve.** Isso é inferência minha a
partir do texto da doc, não uma afirmação da fonte.

### 3.2 Custo com o banco ocioso

**Supabase não escala a zero.** O que existe é **pausa de projeto**, e só no plano Free
([Pricing](https://supabase.com/pricing) e
[Project Pausing](https://supabase.com/docs/guides/platform/free-project-pausing), lidas
2026-09-07):

> "Free projects are paused after **1 week of inactivity**."

A restauração é manual (um clique no Studio), e há uma janela de 90 dias após a pausa para
restaurar (mudança anunciada no changelog de 2024; antes era 1 ano). Em plano pago:

> "No projects in your Pro Plan organization will be paused."

Ou seja: **num plano pago o custo ocioso é o custo cheio**, igual ao Cloud SQL. E o Free não é
scale-to-zero — é desligar o projeto e exigir intervenção humana para religar.

### 3.3 Custo do menor tier utilizável

[Pricing](https://supabase.com/pricing) e
[Compute and Disk](https://supabase.com/docs/guides/platform/compute-and-disk) (lidas
2026-09-07):

| | Free | Pro | Team |
|---|---|---|---|
| Mensalidade | $0 | **$25/mês** | $599/mês |
| Banco | 500 MB (shared CPU, 500 MB RAM) | 8 GB de disco inclusos, depois $0,125/GB | idem |
| Egress | 5 GB inclusos | 250 GB inclusos, depois $0,09/GB | idem |
| Crédito de compute | — | $10/mês (cobre um Micro) | $10/mês |
| Backup | **não incluso** | diários, retidos 7 dias | diários, retidos 14 dias |
| PITR | — | add-on $100/mês por 7 dias de retenção | idem |
| Pausa por inatividade | sim, após 1 semana | não | não |

Compute (mesma doc), com o que interessa para pooling:

| Instância | CPU | RAM | Preço | Conexões diretas | Clientes no pooler |
|---|---|---|---|---|---|
| **Nano** (Free) | shared | 0,5 GB | $0 | 60 | 200 |
| **Micro** | 2-core shared | 1 GB | $0,01344/h ≈ **$10/mês** | 60 | 200 |
| Small | 2-core shared | 2 GB | $0,0206/h ≈ $15/mês | 90 | 400 |
| Medium | 2-core shared | 4 GB | $0,0822/h ≈ $60/mês | 120 | 600 |

Na prática, o **menor tier utilizável com backup é Pro a $25/mês** (o crédito de $10 cobre o
Micro, então $25 é o total). O Free a $0 existe e é usável, mas sem backup e com 500 MB.

### 3.4 Pooling — e a diferença que decide

Fonte: [Connect to your database](https://supabase.com/docs/guides/database/connecting-to-postgres)
(lida 2026-09-07).

- **Conexão direta:** `db.<ref>.supabase.co:5432` — "long-lived backend services, migrations".
- **Supavisor session mode:** `aws-<região>.pooler.supabase.com:**5432**`.
- **Supavisor transaction mode:** `aws-<região>.pooler.supabase.com:**6543**` — *"ideal for
  serverless or edge functions, which require many transient connections."*
- E o aviso, literal:

  > **"Transaction mode does not support prepared statements. To avoid errors, turn off
  > prepared statements for your connection library."**

A página de troubleshooting
[Disabling Prepared statements](https://supabase.com/docs/guides/troubleshooting/disabling-prepared-statements-qL8lEL)
(lida 2026-09-07) dá a instrução **por driver**, e o nosso está lá:

> **asyncpg** — pass `statement_cache_size=0` to `asyncpg.connect()` and
> `asyncpg.create_pool()`.

(Para Prisma é `?pgbouncer=true`; para psycopg, `prepare_threshold=None`.)

Há também um **Dedicated Pooler (PgBouncer)** em planos pagos, citado na doc de conexão como
alternativa de maior desempenho. O Supavisor passou a repassar `PREPARE` **SQL-level** entre
conexões, mas a doc de conexão continua afirmando que transaction mode não suporta prepared
statements — **trate a instrução `statement_cache_size=0` como a orientação vigente da fonte.**

### 3.5 Backup

Free: **nenhum**. Pro: diários com 7 dias de retenção. Team: 14 dias. PITR é add-on pago
($100/mês por 7 dias de retenção).

---

## 4. Quarta e quinta opções

### 4.1 Prisma Postgres — o caso "escala a zero sem cold start"

Fontes: [Prisma Postgres overview](https://www.prisma.io/docs/postgres/introduction/overview),
[Pricing](https://www.prisma.io/pricing),
[ORM 6.13.0, CI/CD Workflows & pgvector for Prisma Postgres](https://www.prisma.io/blog/orm-6-13-0-ci-cd-workflows-and-pgvector-for-prisma-postgres),
[Announcing Prisma Postgres early access](https://www.prisma.io/blog/announcing-prisma-postgres-early-access)
(lidas 2026-09-07).

- **Fala Postgres de verdade:** *"Any PostgreSQL client works: Prisma ORM, `psql`, Kysely,
  Drizzle, `node-postgres`, or anything else that speaks Postgres."* Logo, asyncpg serve.
- **Pooler incluso:** *"a dedicated PgBouncer instance runs alongside your database, with
  nothing to set up or manage. It also works for serverless and edge deployments."* O **modo**
  (transaction/session) **não está declarado** nessa página — não confirmado.
- **pgvector:** suportado, junto de `pg_search`, `pg_stat_statements`, `citext`, `pg_trgm`,
  `fuzzystrmatch`, `unaccent`. Ressalva da própria fonte: *"extensions only work on new
  instances; if you want to use any of them on your existing instance, you need to reach out to
  Prisma."* A versão do pgvector **não é declarada** — não confirmado.
- **Escala a zero sem cold start relevante:** a Prisma afirma rodar sobre unikernels
  (Unikraft Cloud) com *"cold starts in the order of a few milliseconds"* e *"millisecond
  scale-to-zero"*. **Isto é afirmação de marketing da própria empresa, em blog, não uma
  garantia contratual nem um benchmark reproduzido.**
- **A cobrança não é por tempo de compute, é por operação** — o que muda a natureza da
  pergunta "custo ocioso":

| Plano | Preço | Operações | Storage | Backups |
|---|---|---|---|---|
| Free | $0 | 200k ops/mês | 500 MB | — |
| Starter | $10/mês | 1M ops/mês, depois $8/milhão | 10 GB, depois $2,00/GB | diários, 7 dias |
| Pro | $49/mês | 10M ops/mês, depois $2/milhão | 50 GB, depois $1,50/GB | diários, 7 dias |
| Business | $129/mês | 50M ops/mês, depois $1/milhão | 100 GB | 30 dias |

**Conta minha para o `tick`:** 1.440 ticks/dia × ~30 dias = **43.200 ticks/mês**, e cada
`_tick()` roda pelo menos 3 queries (`run_due_schedules`, `sweep_orphan_runs`,
`sweep_stuck_documents`) → **≥ ~130k operações/mês só de tick**, contra as 200k do Free. Se
"operação" contar cada statement (incluindo `BEGIN`/`COMMIT`), o Free não cabe. **A definição
exata de "operação" da Prisma eu não consegui confirmar** — é o número que precisa ser
checado antes de considerar esta opção.
- Nuvem/regiões: **não declaradas** na página que li — não confirmado.

### 4.2 Aiven for PostgreSQL — plano free permanente

Fonte: [Aiven pricing (PostgreSQL)](https://aiven.io/pricing?product=pg) (lida 2026-09-07).

- **$0/mês**, "1 dedicated VM", 1 CPU, 1 GB RAM, **1 GB de storage total**.
- *"Cannot select a specific cloud or region"* — não dá para colocar perto do Cloud Run.
- *"No integrations or **connection pooling**"* — no free não há PgBouncer.
- Backup: *"Single backup only for disaster recovery"*, sem PITR.
- **Não confirmado:** disponibilidade de pgvector no plano free.

Sempre ligado, então nunca suspende — e o custo ocioso é $0, mas com 1 GB de disco, sem pooler
e sem escolha de região.

### 4.3 AlloyDB

**Não pesquisado nesta rodada.** É a opção GCP-nativa com pgvector + ScaNN, mas não escala a
zero e o piso de preço é claramente acima do Cloud SQL shared-core. Se for necessário, é um
ticket próprio.

---

## 5. Prepared statements + asyncpg + transaction pooling — confirmado no código

O ticket pede confirmação de que o transaction mode quebra prepared statements e do que a
aplicação precisa configurar. **Confirmado, e o detalhe é mais fino do que parece.**

### 5.1 O que a documentação do SQLAlchemy diz

`apps/api/.venv/Lib/site-packages/sqlalchemy/dialects/postgresql/asyncpg.py` (SQLAlchemy
2.0.51, docstring do módulo — é a fonte primária da própria biblioteca):

> "The asyncpg SQLAlchemy dialect makes use of `asyncpg.connection.prepare()` **for all
> statements**. The prepared statement objects are cached after construction […] The size of
> this cache defaults to **100 statements per DBAPI connection** and may be adjusted using the
> `prepared_statement_cache_size` DBAPI argument."

E, sob *"Prepared Statement Name with PGBouncer"*:

> "By default, asyncpg enumerates prepared statements in numeric order, which can lead to
> errors if a name has already been taken for another prepared statement. **This issue can
> arise if your application uses database proxies such as PgBouncer** to handle connections.
> […] you can provide a function that will be called every time a prepared statement is
> prepared:"
> ```python
> engine = create_async_engine(
>     "postgresql+asyncpg://user:pass@somepgbouncer/dbname",
>     poolclass=NullPool,
>     connect_args={"prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__"},
> )
> ```
> **Warning:** "When using PGBouncer, to prevent a buildup of useless prepared statements […]
> it's important to use the `NullPool` pool class, and to configure PgBouncer to use `DISCARD`
> when returning connections."

Referências que a própria docstring cita: `MagicStack/asyncpg#837` e `sqlalchemy/sqlalchemy#6467`.

### 5.2 O que o código realmente faz — e por que `prepared_statement_cache_size=0` NÃO resolve

Lendo o dialeto (mesmo arquivo, `AsyncAdapt_asyncpg_connection._prepare`, linhas ~750-778):

```python
cache = self._prepared_statement_cache
if cache is None:
    prepared_stmt = await self._connection.prepare(
        operation, name=self._prepared_statement_name_func()
    )
```

e `_default_name_func()` (linha ~920) **retorna `None`**.

Agora o asyncpg 0.31.0 (`asyncpg/connection.py`):

```python
async def _prepare(self, query, *, name=None, ...):
    if name is None:
        name = self._stmt_cache_enabled          # linha 656
```
```python
self._stmt_cache_enabled = config.statement_cache_size > 0   # linha 85
```
```python
if isinstance(named, str):
    stmt_name = named
elif use_cache or named:
    stmt_name = self._get_unique_id('stmt')      # '__asyncpg_stmt_{:x}__'
else:
    stmt_name = ''                               # anônimo
```

**Conclusões, verificadas no código:**

1. **Hoje, sem configuração nenhuma**, `statement_cache_size` do asyncpg é 100 (>0) →
   `named=True` → o servidor recebe um prepared statement **nomeado**
   `__asyncpg_stmt_<contador>__`. O contador `_uid` é um **global de processo**, então **cada
   instância nova do Cloud Run recomeça do 1** e reemite os mesmos nomes.
2. **Sob pooler em transaction mode**, várias sessões de cliente compartilham a mesma conexão
   de servidor entre transações → os nomes colidem, ou o statement preparado por um cliente
   desaparece para o outro. É exatamente o cenário de `asyncpg#837`.
3. **`?prepared_statement_cache_size=0` na URL não basta.** Ele só faz `_prepared_statement_cache
   = None`, e o caminho `cache is None` **ainda chama `prepare(..., name=name_func())`** — o
   nome continua sendo gerado pelo asyncpg. Efeito líquido: continua criando statements
   nomeados **e** perde o cache, preparando de novo a cada execução. É a pior das combinações.
4. **O que de fato desliga:** `connect_args={"statement_cache_size": 0}` (parâmetro do
   *asyncpg*, não do SQLAlchemy). Isso torna `_stmt_cache_enabled` falso → `named=False` e
   `use_cache=False` → `stmt_name = ''`, isto é, **statement anônimo**, que é o que sobrevive
   ao transaction pooling. É literalmente a instrução que a doc do Supabase dá para asyncpg.
5. **Alternativa** (quando se quer manter prepared statements nomeados): o par
   `prepared_statement_name_func=lambda: f"__asyncpg_{uuid4()}__"` + `poolclass=NullPool` +
   `DISCARD` no retorno da conexão — como a docstring do SQLAlchemy prescreve. `NullPool`
   significa **abrir e fechar conexão por checkout**, o que anula o pool da aplicação.

### 5.3 Como isso cai em cada fornecedor

| | O que o pooler suporta | O que a aplicação precisa mudar |
|---|---|---|
| **Neon** (PgBouncer ≥1.22, transaction) | prepared statements **a nível de protocolo** (o que asyncpg usa); SQL-level `PREPARE` não | Em princípio **nada** além de manter `pool_pre_ping` (já tem). Colisão de nomes entre processos é o risco residual — o `prepared_statement_name_func` com UUID é o seguro barato. |
| **Supabase** (Supavisor, transaction, :6543) | doc afirma **não suportar** prepared statements | `connect_args={"statement_cache_size": 0}` — instrução explícita da doc para asyncpg |
| **Supabase** (Supavisor, session, :5432) | suporta | nada |
| **Cloud SQL MCP** (transaction, :6432/:3307) | suporta **se** `max_prepared_statements > 0` | ajustar a flag do pooler; e a instância precisa ser Enterprise Plus (§1.4) |
| **Cloud SQL direto** (:5432, sem pooler) | N/A — conexão dedicada | nada; o problema vira `max_connections` (25/50) |
| **Prisma Postgres** (PgBouncer dedicado) | modo **não declarado** | não confirmado |

### 5.4 A aritmética que estoura `max_connections`

Pool default: **15 por processo** (5 + 10). No desenho atual há três tipos de processo (`api`,
`worker`, `beat`), cada um com seu engine global (`db/base.py`). Contra `max_connections = 25`
de um `db-f1-micro`, isso significa que **duas instâncias de Cloud Run já bastam** para o
segundo processo levar `FATAL: sorry, too many clients already`. O `beat`, por chamar
`dispose_engine()` a cada tick, é o único que não acumula.

---

## 6. "Acorda a cada query" — resposta explícita

**Sim, e o problema é maior do que "acorda": é que nunca chega a dormir.**

`apps/api/src/enxame/tasks/beat.py::_tick()` abre uma sessão de banco e roda três queries **a
cada 60 segundos**, 1.440 vezes por dia. O intervalo entre dois toques no banco é de 1 minuto.

- **Neon** suspende após **5 minutos** de inatividade. Com um toque por minuto, a janela de
  inatividade nunca é atingida: **a compute fica ativa 24/7 e o scale-to-zero da Neon nunca
  dispara.** O custo ocioso passa de "$0" para os ~182,5 CU-h/mês da §2.3 — que estouram a cota
  do Free e custam ~$19/mês no Launch. Mesmo no plano Scale, o mínimo configurável de
  suspensão é **1 minuto**, ou seja, exatamente o período do tick: não há folga.
- **Supabase** não tem scale-to-zero, então o tick não muda o custo. O que ele muda é o
  **oposto**: a pausa do Free ("1 semana de inatividade") **nunca aconteceria**, então um
  projeto Free com o tick rodando se mantém vivo indefinidamente sem intervenção humana.
- **Cloud SQL** não escala a zero de qualquer forma; o tick é irrelevante para o custo.
- **Prisma Postgres** cobra por operação, então o tick vira custo **linear e visível**
  (~130k+ ops/mês, §4.1) em vez de "compute acordada".

Detalhe agravante para qualquer banco que suspenda: o `finally: await dispose_engine()` do
`_tick()` **fecha o pool a cada tick**, então cada minuto abre uma conexão TCP+TLS nova. Se
algum dia o tick ficar mais esparso que a janela de suspensão, **cada tick pagaria um cold
start inteiro** — porque o despertar da Neon acontece na conexão, e o tick nunca reaproveita
conexão.

---

## 7. Tabela comparativa

| | **Cloud SQL (Enterprise, `db-f1-micro`)** | **Neon (Launch)** | **Supabase (Pro / Micro)** | **Prisma Postgres (Starter)** | **Aiven free** |
|---|---|---|---|---|---|
| **pgvector** | 0.8.5 em PG 13+ | 0.8.0 em PG 14–17; 0.8.6 em PG 18 | sim, versão **não declarada** | sim (Early Access), versão não declarada | **não confirmado** |
| **Habilitação** | `CREATE EXTENSION`, exige papel `cloudsqlsuperuser` (o `postgres` default tem) | `CREATE EXTENSION vector`, todos os planos, por database | dashboard ou `create extension vector with schema extensions` | via console/doc de extensões; só instâncias novas | — |
| **Escala a zero?** | **Não.** Só parada manual, e não acorda por conexão | **Sim**, após 5 min (1 min–always-on no Scale) | **Não.** Free *pausa* após 1 semana, restauração manual | **Sim**, cobrança por operação | Não (sempre ligado, $0) |
| **Custo ocioso** | custo cheio (≈ $7,67/mês + disco). Parado: storage + IP continuam | **$0 de compute** enquanto suspenso; storage continua | custo cheio ($25/mês); Free = $0 mas pausado e manual | sem compute cobrada; só ops + storage | $0 |
| **Custo ocioso *neste* projeto (tick 1 min)** | ≈ **$7,67/mês** + disco | **nunca suspende** → 182,5 CU-h ≈ **$19,35/mês** + storage; estoura o Free | ≈ **$25/mês** (mas mantém o Free vivo sem pausar) | ≥ ~130k ops/mês — pode estourar o Free de 200k | $0 |
| **Menor tier utilizável / mês** | $7,67 (`db-f1-micro`, sem SLA) + $0,17/GiB SSD | $0 (Free, 100 CU-h) ou pay-as-you-go | $0 (Free, sem backup) ou **$25** (Pro) | $0 (Free) ou **$10** (Starter) | $0 |
| **Storage incluso** | nenhum; $0,17/GiB-mês | 0,5 GB (Free) / $0,35 GB-mês | 500 MB (Free) / 8 GB (Pro) | 500 MB (Free) / 10 GB (Starter) | 1 GB total |
| **Egress incluso** | intra-região grátis; internet $0,19/GiB | 5 GB (Free) / 500 GB (pagos) | 5 GB (Free) / 250 GB (Pro) | não declarado | não declarado |
| **Pooler** | **Managed Connection Pooling só em Enterprise Plus** (piso ≈ $184/mês) | PgBouncer, **transaction**, até 10k conexões, endpoint `-pooler` | Supavisor: **session** :5432 e **transaction** :6543; Dedicated PgBouncer nos pagos | PgBouncer dedicado incluso, **modo não declarado** | **nenhum** |
| **Transaction mode quebra prepared statements?** | suporta com `max_prepared_statements > 0` | **não** — PgBouncer ≥1.22 faz protocol-level | **sim** — doc manda `statement_cache_size=0` no asyncpg | não confirmado | — |
| **`max_connections`** | **25** (0,6 GB) / 50 (1,7 GB) | ~419 diretas, 10k via pooler | 60 diretas / 200 no pooler (Nano e Micro) | não declarado | não declarado |
| **Backup incluso** | automatizado, **cobrado** $0,08/GiB-mês; sem franquia confirmada | PITR 6 h (Free) / 7 d (Launch) / 30 d (Scale), $0,20/GB-mês | **nenhum no Free**; 7 dias no Pro; PITR $100/mês | 7 dias de diários no Starter | 1 backup para DR |
| **Região perto do Cloud Run** | mesma região GCP | **nenhuma região GCP** (só AWS; São Paulo existe) | AWS | não declarado | **não escolhível** |

---

## 8. O que não consegui confirmar

Registro explícito, para ninguém tratar como fato:

1. **Versão do PostgreSQL e do pgvector no Supabase.** Nenhuma das páginas de doc que li
   declara. Só uma instância real responde.
2. **Franquia gratuita de backup no Cloud SQL.** A página de preços cobra "Backups (used)" por
   GiB-hora e não menciona nenhum GiB incluso; não achei afirmação em nenhum sentido.
3. **Restart automático de instância Cloud SQL parada** após N dias — nada na doc de
   start/stop.
4. **Cold start da Neon com números.** A fonte só diz "a few hundred milliseconds"; não há
   p50/p99 publicados.
5. **Modo do PgBouncer do Prisma Postgres**, a definição de "operação" que ele cobra, o cloud
   e as regiões — nada disso está nas páginas que li.
6. **pgvector no plano free da Aiven.**
7. **AlloyDB** — não pesquisado nesta rodada.
8. **Latência real GCP (Cloud Run) → AWS São Paulo (Neon)** — não medida. Só registro que o
   caminho cruza nuvens.

---

## 9. Fontes (todas lidas em 2026-09-07)

**Cloud SQL**
- https://cloud.google.com/sql/pricing
- https://docs.cloud.google.com/sql/docs/postgres/extensions
- https://docs.cloud.google.com/sql/docs/postgres/instance-settings
- https://docs.cloud.google.com/sql/docs/postgres/flags
- https://docs.cloud.google.com/sql/docs/postgres/managed-connection-pooling
- https://docs.cloud.google.com/sql/docs/postgres/start-stop-restart-instance

**Neon**
- https://neon.com/pricing
- https://neon.com/docs/introduction/plans
- https://neon.com/docs/introduction/scale-to-zero
- https://neon.com/faqs/free-plan-limits-and-quotas
- https://neon.com/docs/extensions/pgvector
- https://neon.com/docs/extensions/pg-extensions
- https://neon.com/docs/connect/connection-pooling
- https://neon.com/docs/manage/computes
- https://neon.com/docs/introduction/regions
- https://neon.com/docs/guides/benchmarking-latency

**Supabase**
- https://supabase.com/pricing
- https://supabase.com/docs/guides/platform/compute-and-disk
- https://supabase.com/docs/guides/platform/free-project-pausing
- https://supabase.com/docs/guides/platform/billing-on-supabase
- https://supabase.com/docs/guides/database/extensions/pgvector
- https://supabase.com/docs/guides/database/connecting-to-postgres
- https://supabase.com/docs/guides/troubleshooting/disabling-prepared-statements-qL8lEL

**Prisma / Aiven**
- https://www.prisma.io/docs/postgres/introduction/overview
- https://www.prisma.io/pricing
- https://www.prisma.io/blog/orm-6-13-0-ci-cd-workflows-and-pgvector-for-prisma-postgres
- https://www.prisma.io/blog/announcing-prisma-postgres-early-access
- https://aiven.io/pricing?product=pg

**Código (fontes primárias locais)**
- `apps/api/.venv/Lib/site-packages/sqlalchemy/dialects/postgresql/asyncpg.py` (SQLAlchemy 2.0.51)
- `apps/api/.venv/Lib/site-packages/sqlalchemy/pool/impl.py`
- `apps/api/.venv/Lib/site-packages/asyncpg/connection.py` (asyncpg 0.31.0)
- `apps/api/src/enxame/db/base.py`, `apps/api/src/enxame/config.py`,
  `apps/api/src/enxame/tasks/beat.py`, `apps/api/alembic/versions/0003_knowledge.py`,
  `docker-compose.yml`
