# 02: Postgres com pgvector que escala a zero

**Type:** research
**Status:** resolved
**Blocked by:** None

## Question

Quais opções de Postgres gerenciado servem a este projeto, e quanto custam paradas?

O projeto usa `pgvector/pgvector:pg16` e depende de pgvector para a busca semântica da base de
conhecimento (§5.4). `database_url` é obrigatório em `config.py`, sem default. As migrations são
Alembic (6 revisões, `0001_initial` a `0006_subagents`).

O que precisa voltar, com fonte primária, para **Cloud SQL**, **Neon** e **Supabase** (e
qualquer quarta opção que apareça):

- **pgvector**: suportado? Em qual versão de Postgres, e a extensão precisa de habilitação
  manual ou de privilégio que um usuário gerenciado não tem?
- **Custo com o banco ocioso.** É a métrica que decide. Cloud SQL tem instância sempre ligada;
  Neon tem suspensão automática — em quanto tempo suspende, quanto custa suspenso, e quanto
  demora para acordar na primeira query.
- **Custo do tier mínimo utilizável** por mês, e o que está incluso (armazenamento, egress).
- **Pooling a partir de serverless.** Cloud Run abre N instâncias, cada uma com seu pool
  SQLAlchemy — o padrão que estoura `max_connections`. Cada opção oferece pooler
  (PgBouncer/Neon proxy)? Em modo transaction ou session? **Modo transaction quebra prepared
  statements**, que é o que o driver async do SQLAlchemy usa por padrão — confirmar se isso
  exige configuração no lado da aplicação.
- **Backup**: o que vem de graça em cada uma.
- Se alguma delas **acorda a cada query**, dizer isso explicitamente: com o `tick` de minuto em
  minuto (ticket 08) um banco que suspende nunca chega a suspender.

## Context

Subagente de research disparado em 2026-09-07. Achados em
`.scratch/enxame-fase-7-nuvem/research/02-postgres-pgvector-que-escala-a-zero.md`.

## Answer

Resolvido em 2026-09-07. Documento em
`.scratch/enxame-fase-7-nuvem/research/02-postgres-pgvector-que-escala-a-zero.md`.

**A inversão que ninguém esperava: o `tick` de 60s torna a Neon mais cara que o Cloud SQL.**
A Neon suspende após 5 min de inatividade, mas `_tick()` toca o banco 1.440×/dia, então a compute
fica ativa 24/7: 182,5 CU-h/mês, o que estoura as 100 CU-h do plano Free e custa **~$19,35/mês**
no Launch. Sem o tick seria ~$0,80. O mínimo de suspensão configurável é 1 minuto, sem folga.
Enquanto isso o Cloud SQL `db-f1-micro` custa **~$7,67/mês** fixos. **A decisão do ticket 08 vale
literalmente ~$18,55/mês aqui** — é a maior alavanca de custo do mapa.

**Pooling é o segundo problema, e é grave no tier barato.** O pooler do Cloud SQL só existe em
Enterprise Plus, cujo mínimo é 2 vCPU/16 GiB ≈ **$184/mês**. No `db-f1-micro` não há pooler e
`max_connections` é **25**, contra o pool default de 15 por processo do SQLAlchemy: **duas
instâncias de Cloud Run já estouram.** Qualquer desenho no tier barato precisa de `NullPool` ou
pool minúsculo, decidido explicitamente.

**Prepared statements sob transaction pooling: há divergência de fonte, e o ticket 11 tem que
resolver com teste, não com leitura.** O dialeto asyncpg do SQLAlchemy sempre nomeia o statement.
A documentação do próprio SQLAlchemy (`dialects/postgresql/asyncpg.py`, seção *Prepared Statement
Name with PGBouncer*) prescreve nomes dinâmicos via
`connect_args={"prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__"}` **com
`poolclass=NullPool`**; o research encontrou a orientação do Supabase, que manda
`connect_args={"statement_cache_size": 0}`. São remédios diferentes para o mesmo sintoma e as
fontes não concordam sobre qual basta. Testar contra o provedor escolhido.

**Onde cada um cai:** Neon suporta prepared statements (PgBouncer ≥1.22) e não exige mudança —
mas **não tem nenhuma região GCP**, só AWS, então seria cross-cloud a partir do Cloud Run.
Supabase em transaction mode não suporta e exige a configuração acima; o Free ($0) pausa após uma
semana ociosa, o que com o tick nunca aconteceria — aqui a favor —, mas não tem backup.

**Quarta opção que apareceu:** Prisma Postgres, Postgres nativo com PgBouncer incluso, cobrando
por operação ($0 até 200k/mês). O tick sozinho gera ~130k ops/mês e a definição de "operação" não
está documentada — risco de conta imprevisível.

Não confirmados e registrados como tal: versão de PG/pgvector no Supabase, franquia de backup do
Cloud SQL, p50/p99 de cold start da Neon, modo do pooler e regiões do Prisma, AlloyDB.
