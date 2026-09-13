# 09: Fila sem Celery e Redis

**Type:** grilling
**Status:** open
**Blocked by:** 01, 03

## Question

O trabalho assíncrono continua sendo Celery, ou vira push HTTP? E o `worker` continua existindo
como processo?

O ticket mais caro do mapa, porque `tasks/celery_app.py` documenta várias escolhas com
consequência, e cada uma precisa de equivalente ou de renúncia explícita:

- `accept_content` e `result_accept_content` limitados a JSON. É **fronteira de segurança**, não
  preferência: pickle no broker é execução de código arbitrário, e o Redis não tem autorização
  por chave para servir de rede.
- Dois limites de tempo, soft e hard, com margem de 60s entre eles. O soft levanta
  `SoftTimeLimitExceeded` *dentro* da task, onde o executor escreve o estado terminal; o hard
  mata o processo, e processo morto não escreve nada, deixando a run em `running` sem ninguém
  para recuperá-la — que é a razão de existir o `sweep_orphan_runs` do ticket 08.
- `task_acks_late` com prefetch 1, seguros porque o `RunExecutor` recusa reentrega de uma run que
  já começou.
- O id da task é sempre o id da run, porque o cancelamento revoga por id.
- Anotação dando à ingestão os seus próprios limites (1800s), já que ela divide fila com a
  execução de runs.

E o fato que o ticket 01 vai trazer e que pode decidir tudo sozinho: **Cloud Run corta CPU fora
de request por padrão.** Um worker Celery que consome de um broker trabalha fora de request. Se
manter CPU sempre alocada impedir escalar a zero, o modelo de worker de hoje não existe na
nuvem, e a resposta é push HTTP, com a execução de run virando um endpoint.

Decidir também: **o Redis sobrevive?** Ele é broker, result backend e pub/sub do SSE. Se um
Redis serverless barato falar o protocolo inteiro (ticket 03), a migração encolhe drasticamente
e o ticket 10 desaparece. Se não, os três usos se separam e cada um acha o seu caminho.

## Context (do ticket 01, resolvido em 2026-09-07)

O fato que este ticket esperava chegou, e ele é decisivo: **o modelo de worker de hoje não
existe num Cloud Run *service***.

- CPU fora de request só existe com cobrança por instância, e ainda assim a instância morre em
  até 15 minutos sem request.
- **Mensagem no broker não acorda o serviço.** Só request HTTP acorda uma instância do zero.
- Manter um worker vivo exige `min-instances >= 1`: ~$49,93/mês por 1 vCPU/512 MiB em
  `us-central1`, ~$59,91 em São Paulo. Isso é o oposto do critério de custo do mapa.
- **Existe recurso dedicado**: Cloud Run *worker pools*, pull-based, mais barato por vCPU-s — mas
  **sem autoscaling nativo**. Escala manual; autoscaling por profundidade de fila é código que
  alguém escreve.

Ou seja: "Celery sobrevive" deixou de ser uma opção barata. O espaço real ficou entre **push
HTTP** (execução de run vira endpoint, e a instância acorda porque chega request) e **worker pool
com escala manual**. Decidir também o que fazer com o SSE, que segura request em voo e portanto
mantém CPU alocada e cobrada enquanto durar.

## Context (do ticket 03, resolvido em 2026-09-07)

**A pergunta "o Redis sobrevive?" tem resposta: sim, por $10/mês.** A Upstash fala `SUBSCRIBE`
em conexão TCP persistente (não só REST), tem página oficial de integração com Celery, e o plano
Fixed 250MB a **$10/mês** preserva os sete requisitos que `celery_app.py` documenta. Memorystore
custa ~$35,77 (Basic) ou ~$22,48 (Valkey `custom-pico`, sem SLA), mais conector VPC.

**Mas isso não fecha o ticket, e é aqui que os dois research se cruzam:** os $10 mantêm o
*código* intacto e não resolvem onde o *worker* mora. O ticket 01 mostrou que um worker Celery
não sobrevive num Cloud Run service a custo baixo — broker não acorda instância, e mantê-la viva
custa ~$49,93/mês. As combinações reais ficaram duas:

- **Upstash + Cloud Run worker pool** (escala manual): o código não muda uma linha, os sete
  requisitos ficam de pé, e o custo é o do pool sempre acordado mais os $10.
- **Cloud Tasks push**: o worker desaparece, a instância acorda porque chega request HTTP, e o
  repouso é **$0** de verdade (até 1M operações/mês). O preço são os requisitos abaixo.

**O que o Cloud Tasks quebra, com precisão:** os dois limites de tempo (o teto é 30 minutos, e
não existe o par soft/hard com margem de 60s — logo o `SoftTimeLimitExceeded` que hoje permite ao
executor escrever o estado terminal não tem equivalente) e parte da revogação. **Nomear e deletar
tarefa por nome existe**, o que cobre `POST /runs/{id}/cancel` para uma tarefa ainda não
despachada, mas não há `terminate` de uma execução em andamento.

**Pub/Sub está descartado**, e não por preferência: o ack deadline máximo é **600s e não pode ser
estendido em push**, enquanto o hard limit do run é 660s e o da ingestão 1860s — nenhum dos dois
cabe, e a mensagem seria reentregue por cima de um run em andamento.
