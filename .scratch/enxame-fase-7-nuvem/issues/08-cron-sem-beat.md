# 08: Cron sem beat

**Type:** grilling
**Status:** open
**Blocked by:** 01, 03

## Question

O `beat` não existe no Cloud Run. Como os gatilhos cron disparam, e como as duas varreduras de
recuperação continuam acontecendo?

**O que o `tick` realmente faz** (`tasks/beat.py`). São três responsabilidades, e a decisão
precisa cobrir as três, não só a primeira:

1. `run_due_schedules` — dispara gatilhos cron vencidos. A única que é de fato "cron".
2. `sweep_orphan_runs` — recupera runs cujo worker morreu, usando `run_soft_time_limit`.
3. `sweep_stuck_documents` — o mesmo para ingestões, com `ingestion_soft_time_limit` (1800s).

`celery_app.py` documenta que o intervalo de 60s é *"a resolução de todo agendamento do
sistema"*: uma expressão cron que nomeia um minuto dispara dentro de um minuto, e nada mais fino
é expressável. Reduzir essa resolução é mudança de comportamento visível ao usuário; se a
decisão reduzir, isso é emenda à spec §3.6, não detalhe de infraestrutura.

As formas na mesa:

- **Cloud Scheduler batendo a cada minuto** num endpoint HTTP. Simples, e acorda o serviço 1.440
  vezes por dia, o que provavelmente acorda o banco junto e mata o scale-to-zero dele
  (ticket 11). Preço no ticket 03.
- **Tarefa que se reagenda.** Ao terminar, o `tick` calcula o **próximo horário devido** entre
  todos os gatilhos cron e agenda uma única tarefa para aquele instante. Sem gatilho cron
  cadastrado, nada roda e nada acorda: custo-zero de verdade. Custa um agendamento que precisa
  sobreviver a deploy, a falha, e a alteração de gatilho pela interface (cadastrar um gatilho
  mais cedo que o próximo agendado obriga a reagendar).
- **Híbrido**: Scheduler raro, a cada 15 minutos, só para as varreduras de recuperação, que não
  têm exigência de resolução de minuto; e reagendamento para os cron.

Preservar o que já está protegido: o `tick` é imune a sobreposição por `FOR UPDATE SKIP LOCKED`,
e o schedule declara `expires` para que um backlog de ticks não vire trabalho repetido. Qualquer
desenho novo mantém as duas propriedades.

## Context (do ticket 01, resolvido em 2026-09-07)

Um fato que favorece a forma "tarefa que se reagenda": **só request HTTP acorda uma instância do
zero** — mensagem em broker não acorda. Logo qualquer desenho baseado em push HTTP (Cloud Tasks
com `schedule_time`, ou Cloud Scheduler) funciona sobre um serviço que escala a zero, e a
instância sobe, faz o tick e morre. Preço e limite de `schedule_time` vêm do ticket 03.

Cuidado registrado: **healthcheck probes forçam cobrança por instância**, o que anula o
custo-zero sem ninguém perceber. Qualquer serviço que exista só para receber o tick não deve
declarar probe.

## Context (do ticket 02, resolvido em 2026-09-07)

**Este ticket ganhou preço.** O research do Postgres mostrou que a Neon suspende após 5 minutos
de inatividade, mas o `tick` toca o banco 1.440×/dia e a mantém acordada 24/7: **~$19,35/mês
contra ~$0,80 se nada a acordasse.** O mínimo de suspensão configurável é 1 minuto, então não há
folga a explorar.

Ou seja, a escolha entre "Cloud Scheduler batendo todo minuto" e "tarefa que se reagenda" não é
estética: vale **~$18,55/mês**, que neste orçamento é a maior alavanca de custo do mapa. E o
efeito é assimétrico — com polling de minuto o Cloud SQL `db-f1-micro` (~$7,67 fixos) fica mais
barato que a Neon; sem polling, a Neon fica quase de graça e ganha com folga.

**Portanto este ticket decide o ticket 11, não o contrário** — o bloqueio 11←08 está correto.

## Context (do ticket 03, resolvido em 2026-09-07)

Cloud Scheduler: **$0** (três jobs grátis por conta), unix-cron de cinco campos, **um minuto é o
piso** — o que confirma a resolução que `celery_app.py` já documenta. Não cobre o `expires` que o
schedule do Celery declara hoje; se dois ticks se acumularem, é preciso reproduzir essa proteção.

Cloud Tasks permite `schedule_time` no futuro e **nomear/deletar tarefa por nome**, o que serve
tanto ao reagendamento quanto à revogação por id. Ressalva citada: o id de uma tarefa deletada só
volta a ser usável **depois de até 24 horas** — irrelevante aqui, porque o id usado é o do run e
nunca se repete.
