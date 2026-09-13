# 10: SSE em tempo real sem pub/sub

**Type:** grilling
**Status:** open
**Blocked by:** 09

## Question

Se o Redis não sobreviver ao ticket 09, como o CA4 continua sendo verdade?

CA4: *"Uma execução exibe, em tempo real, cada passo de raciocínio e cada chamada de
ferramenta."* Hoje isso é `adapters/redis_bus.py` publicando num canal por run, consumido pelo
SSE em `apps/web/src/app/api/stream/[runId]/route.ts`.

O que o desenho atual garante, e que um substituto precisa garantir ou renunciar
explicitamente:

- **Subscrever antes de ler o histórico.** O `subscription` é context manager justamente para
  que a ordem segura seja a única oferecida. Subscrever depois de ler o histórico perde tudo
  publicado no meio, e o docstring explica a consequência: o cliente fica esperando para sempre
  um evento que nunca vem, numa conexão que ninguém fecha.
- **Deduplicação pelo ordinal do passo**, não por contagem do leitor. O preço de subscrever
  primeiro é entrega dupla, e a única chave confiável é a que o banco atribuiu.
- **A fonte durável é `run_steps`**, não o barramento. Pub/sub sem buffer nem replay é escolha
  deliberada, não limitação aceita por descuido.

As formas na mesa:

- **Redis serverless sobrevive**: nada muda, e este ticket fecha em cinco minutos.
- **Polling de `run_steps`** pelo endpoint de stream. Remove o Redis do caminho inteiro e usa a
  fonte durável direto; custa latência (o intervalo do poll) e leitura de banco por viewer
  aberto — e o banco pode ser o que escala a zero (ticket 11), então cada poll é dinheiro.
- **Pub/Sub da GCP** como barramento. Entrega push para o serviço que segura o SSE, o que exige
  que *aquela instância específica* receba. Problema real com N instâncias, e precisa desenho.

Decidir também: com o Cloud Run tendo timeout máximo de request (ticket 01), **o que acontece
com uma conexão SSE que chega nesse limite**. O cliente reconecta, e o desenho tem que tolerar
reconexão sem perder passo nem duplicar.

## Context (do ticket 01, resolvido em 2026-09-07)

Duas restrições duras entraram:

- **Firebase Hosting corta qualquer request em 60 segundos**, com 504, sem exceção documentada
  para streaming. Se o SSE for roteado por um rewrite do Hosting (o desenho que o ticket 15
  considera), a conexão morre em 60s independentemente do timeout do Cloud Run. Uma run pode
  durar até `run_soft_time_limit` = 600s.
- **Timeout do Cloud Run**: padrão 300s, máximo 3600s, com o startup contando contra ele. Mesmo
  falando direto com o Cloud Run, há um teto — o cliente **vai** precisar reconectar, e o desenho
  tem que tolerar reconexão sem perder passo nem duplicar.

Consequência prática: reconexão deixou de ser detalhe e virou requisito. E se o Hosting ficar no
caminho, o intervalo entre reconexões é de 60s, o que muda a conta de "polling é caro demais" —
com reconexão a cada minuto, polling e SSE começam a se parecer.

Nota: SSE aberto conta como request em voo, então mantém CPU alocada e **cobrada** durante toda
a conexão. Um viewer esquecido aberto é dinheiro.

## Context (do ticket 03, resolvido em 2026-09-07)

**Este ticket pode fechar sem trabalho, se o ticket 09 escolher Upstash.** O `SUBSCRIBE` funciona
em TCP persistente, com a mesma API de `redis-py` que `adapters/redis_bus.py` já usa — nada muda.

**Se o Redis cair, Pub/Sub não é o substituto**, por três fatos: entrega push vai para *uma*
instância escolhida pelo Cloud Run, não para a que segura a conexão daquele viewer; o modelo de um
canal por run viraria uma subscription por viewer, contra o teto de 10.000 por projeto; e o
Pub/Sub **tem** buffer e replay de 7 dias, que é o oposto explícito da premissa documentada em
`redis_bus.py`. Sobra o polling de `run_steps`.

**Ponto não confirmado que vale medir:** a Upstash não publica o teto de conexões concorrentes por
plano. Importa porque o SSE abre **uma conexão de pub/sub por viewer** — com o plano de $10, isso
é um limite desconhecido no caminho do CA4.
