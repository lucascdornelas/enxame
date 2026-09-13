# 11: Postgres — qual, e como conectar de serverless

**Type:** grilling
**Status:** open
**Blocked by:** 02, 08

## Question

Qual Postgres, e como o Cloud Run fala com ele sem estourar conexão?

Bloqueado pelo ticket 08 por uma razão específica: **um banco que suspende sozinho nunca
suspende se algo o acorda de minuto em minuto.** A decisão de cron precisa estar tomada antes,
ou esta é tomada sobre premissa falsa.

O que decidir:

- **Qual provedor**, com os números do ticket 02 na mão, contra o critério de custo do mapa:
  custo fixo com zero clientes, mais custo marginal de um cliente parado.
- **Pooling.** N instâncias de Cloud Run vezes o pool do SQLAlchemy é o jeito clássico de
  esgotar `max_connections`. Pooler externo, pool de tamanho 1 por instância, ou `NullPool`? Se
  o pooler rodar em modo *transaction*, prepared statements quebram — e o driver async do
  SQLAlchemy usa prepared statements por padrão. Confirmar e configurar, não torcer.
- **Cold start do banco.** Se o banco suspende, a primeira query paga o tempo de acordar, que se
  soma ao cold start do Cloud Run. É o que o usuário sente ao abrir a página depois de horas.
  Quanto é aceitável?
- **pgvector**: a habilitação da extensão nas migrations existentes funciona no provedor
  escolhido, ou exige privilégio que um usuário gerenciado não tem?
- **O `dispose_engine` continua necessário?** `tasks/beat.py` e `tasks/runs.py` o chamam no
  `finally` porque `asyncio.run` cria um loop novo por task enquanto `db.base` guarda a engine
  num global: o pool sobrevive ao loop, e a task seguinte pega conexão de um loop fechado, com
  erro que não nomeia banco nenhum. Se o modelo de execução mudar (ticket 09), reavaliar se isso
  ainda protege ou se passa a atrapalhar.

## Context (do ticket 02, resolvido em 2026-09-07)

O comparativo completo está no research. Os três fatos que mudam a forma desta decisão:

1. **A premissa do ticket se confirmou e inverteu o ranking.** Com o `tick` de minuto em minuto,
   a Neon nunca suspende: ~$19,35/mês contra os ~$7,67 fixos do Cloud SQL `db-f1-micro`. Sem o
   tick, a Neon cai para ~$0,80 e ganha. **Não decida isto antes do ticket 08.**
2. **Não há pooler no tier barato.** O pooler do Cloud SQL só existe em Enterprise Plus, mínimo
   2 vCPU/16 GiB ≈ **$184/mês**. E `max_connections` do `db-f1-micro` é **25** contra o pool
   default de 15 por processo do SQLAlchemy: **duas instâncias de Cloud Run já estouram.**
   `NullPool` ou pool explicitamente minúsculo deixou de ser refinamento e virou requisito.
3. **Prepared statements: as fontes discordam, e isto se resolve com teste.** A documentação do
   SQLAlchemy (`dialects/postgresql/asyncpg.py`, seção *Prepared Statement Name with PGBouncer*)
   prescreve `connect_args={"prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__"}`
   junto com `poolclass=NullPool`; a orientação do Supabase manda
   `connect_args={"statement_cache_size": 0}`. São remédios diferentes para o mesmo sintoma.
   Testar contra o provedor escolhido antes de fechar.

Ponto que não estava no ticket: **a Neon não tem nenhuma região GCP** (só AWS). Escolhê-la
significa cross-cloud a partir do Cloud Run, com latência e egress a conferir.
