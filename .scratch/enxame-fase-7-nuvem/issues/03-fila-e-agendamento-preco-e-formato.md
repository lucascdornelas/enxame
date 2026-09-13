# 03: Fila e agendamento na GCP — preço e formato

**Type:** research
**Status:** resolved
**Blocked by:** None

## Question

Quais são as formas de enfileirar trabalho e de agendar tempo na GCP, quanto custam, e o que
cada uma exige que o código faça de diferente?

Hoje: Celery com Redis como broker **e** como result backend (`tasks/celery_app.py`), mais
Celery Beat publicando `tick` a cada 60s. O Redis também carrega o pub/sub do SSE
(`adapters/redis_bus.py`) — são dois usos do mesmo servidor, e podem ser separados.

O que precisa voltar, com fonte primária:

- **Memorystore (Redis gerenciado da GCP)**: menor configuração possível e seu custo mensal.
  Provável eliminador; confirmar o número.
- **Redis serverless de terceiro (Upstash e equivalentes)**: preço por request, e — decisivo —
  **fala o protocolo Redis inteiro, incluindo `SUBSCRIBE`/`PUBLISH` em conexão persistente?**
  Se sim, Celery e o `redis_bus` sobrevivem inteiros e a migração encolhe muito. Se o pub/sub só
  existe via REST, o ticket 10 muda de forma.
- **Cloud Tasks**: preço, como funciona o push HTTP para um serviço Cloud Run, autenticação
  (OIDC), retry e backoff, **agendamento de uma tarefa para um instante futuro**
  (`schedule_time`) e **limite de quão longe no futuro**. Também: dá para **nomear** uma tarefa
  e **deletá-la por nome**? O `POST /runs/{id}/cancel` de hoje revoga por `task_id = run_id`, e
  precisa de equivalente.
- **Cloud Scheduler**: preço por job/mês, quantos jobs no tier gratuito, resolução mínima
  (aceita a cada minuto?), e como autentica contra um Cloud Run privado.
- **Pub/Sub**: preço, entrega push, e se serve tanto de fila de trabalho quanto de barramento de
  eventos do SSE.

Para cada opção, registrar o que ela **exige que o código perca ou refaça** — `task_acks_late`,
`worker_prefetch_multiplier=1`, os dois limites de tempo (soft e hard, com a margem de 60s), e a
revogação por id. Esses são requisitos, não detalhes: estão documentados em
`tasks/celery_app.py` com a razão de cada um.

## Context

Subagente de research disparado em 2026-09-07. Achados em
`.scratch/enxame-fase-7-nuvem/research/03-fila-e-agendamento-preco-e-formato.md`.

## Answer

Resolvido em 2026-09-07. Documento em
`.scratch/enxame-fase-7-nuvem/research/03-fila-e-agendamento-preco-e-formato.md`. O subagente
morreu num limite de sessão **depois** de salvar; o documento está completo, com quadro
consolidado e índice de fontes.

**Upstash preserva o código inteiro por $10/mês, e isso era a pergunta decisiva.** O
`SUBSCRIBE` funciona em conexão TCP persistente — a página do comando cita *"available over
native Redis TCP … Subscription commands require a dedicated TCP connection"*, com exemplo em
`redis-py` usando exatamente a API que `adapters/redis_bus.py` usa. A Upstash tem página
dedicada de integração com Celery. O plano Fixed 250MB custa **$10/mês** e mantém os sete
requisitos que `celery_app.py` documenta.

**Contra isso, as opções nativas da GCP:**

| Opção | Repouso | Preserva o que o código exige? |
|---|---|---|
| Memorystore Redis Basic 1 GiB | ~$35,77/mês + conector VPC | Tudo |
| Memorystore Valkey `custom-pico` | ~$22,48/mês (sem SLA) | Tudo |
| **Upstash Fixed 250MB** | **$10/mês** | **Tudo** |
| Cloud Tasks | **$0** até 1M operações | Quebra os dois limites de tempo; revogação pela metade |
| Cloud Scheduler (1 job) | **$0** (3 grátis/conta) | Cobre o tick, menos o `expires` |

**Cloud Tasks nomeia e deleta por nome** (serve à revogação por id), mas com duas ressalvas
citadas: id de task deletada só é reutilizável **depois de até 24 horas**, e `create` com id
explícito tem *"significantly increased latency"*. Como o projeto usa `task_id = run_id`, isso é
compatível — um run id nunca se repete.

**Cloud Scheduler aceita um minuto e um minuto é o piso** (unix-cron de cinco campos), o que bate
com o que `celery_app.py` já documenta sobre a resolução do sistema.

**Pub/Sub está descartado para os dois papéis, e por fatos duros.** Como fila: o ack deadline
máximo é **600s e não pode ser estendido em push** — o run tem hard limit de 660s e a ingestão
1860s, então nenhum dos dois cabe, e a mensagem seria reentregue sobre um run em andamento. Não
há deleção por id. Como barramento do SSE: push entrega a *uma* instância escolhida pelo Cloud
Run, não à que segura a conexão daquele viewer; e o Pub/Sub **tem** buffer e replay, o oposto
explícito da premissa que `redis_bus.py` documenta.

**A síntese com o ticket 01, que é o que o ticket 09 precisa ver:** os $10 da Upstash mantêm o
*código* intacto, mas não resolvem onde o *worker* mora — o ticket 01 mostrou que um worker
Celery não sobrevive num Cloud Run service a custo baixo. As combinações reais viraram duas:
**Upstash + worker pool com escala manual** (código intacto, custo do pool sempre acordado), ou
**Cloud Tasks push** (o worker some, a instância acorda por request, custo-zero de verdade — ao
preço dos dois limites de tempo e de parte da revogação).

Não confirmado: o teto documentado de conexões concorrentes por plano da Upstash. Importa porque
o SSE abre **uma conexão de pub/sub por viewer**. E há contradição interna na documentação da
Upstash sobre pub/sub via REST — indiferente aqui, já que o `redis_bus` fala TCP.
