# 13: Migrations sem depends_on, e o seed do CA2

**Type:** grilling
**Status:** open
**Blocked by:** 09, 11

## Question

Quem roda `alembic upgrade head`, e quando? E o agente semeado do CA2, quem cria?

O compose tem um serviço `migrate` dedicado, e três serviços dependem dele por
`service_completed_successfully` — garantia que o Cloud Run não oferece. Sem ela, um deploy pode
subir contêiner de aplicação contra schema velho.

O que decidir:

- **Onde a migration roda.** Cloud Run Job disparado antes de a revisão receber tráfego, passo do
  pipeline de deploy (ticket 19), ou no start do contêiner. A terceira é a tentadora e a
  perigosa: N instâncias subindo em paralelo rodam a migration N vezes.
- **Ordem em relação ao tráfego.** Migrar antes de trocar a revisão significa que, por um
  instante, o código velho fala com o schema novo. Isso é aceitável para estas 6 migrations, ou
  vira regra permanente ("toda migration é compatível para trás")?
- **Rollback.** Se a revisão nova falha depois da migration aplicada, o que acontece.
- **O seed (CA2).** `seed.py` cria o agente funcional sem configuração, e o CA2 exige que ele
  exista. Num deploy de nuvem: roda uma vez, roda a cada deploy sendo idempotente, ou não roda e
  o CA2 vira critério só do compose?

Consultar: `docker-compose.yml` (serviço `migrate`), `apps/api/alembic/`, `src/enxame/seed.py`,
spec §1.4 (CA2).

## Context (do ticket 01, resolvido em 2026-09-07)

Cloud Run Jobs confirmados como caminho viável para `alembic upgrade head`: timeout de até 7
dias, cobrança mínima de um minuto, ~$0,00114 por execução. O custo não é argumento contra —
decidir pela forma, não pelo preço.
