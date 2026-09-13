# 04: Onde hospedar o Langfuse

**Type:** research
**Status:** resolved
**Blocked by:** None

## Question

Onde o Langfuse pode rodar sem dominar a fatura, e quanto custa cada opção?

O `docker-compose.yml` documenta por que são **seis** contêineres e não dois: o SDK Python é 4.x
e exporta por OTLP para `/api/public/otel/v1/traces`, endpoint que o servidor v2 responde com
404; e voltar o SDK para 2.x é impossível porque ele importa `langchain.callbacks.base`, que o
langchain 1.x removeu. Então v3 é obrigatório, e v3 traz ClickHouse, um Redis próprio, um
Postgres próprio e MinIO.

O que precisa voltar, com fonte primária:

- **Langfuse Cloud**: existe tier gratuito? Qual o limite (eventos/mês, retenção), e o preço do
  primeiro tier pago. Onde os dados ficam hospedados (região) — importa porque
  `docs/adr/0001` sustenta um argumento de LGPD.
- **Self-hosted numa VM (Compute Engine)**: requisito mínimo de RAM/CPU do conjunto v3, em
  especial do ClickHouse. Confirmar se a VM `e2-micro` do tier sempre-gratuito da GCP comporta
  (suspeita forte: não). Custo da menor VM que comporta de verdade.
- **ClickHouse escala a zero?** Quase certamente não; confirmar e dizer com todas as letras,
  porque é o que torna o tracing a linha mais cara de um deploy que fora isso custa quase nada.
- Existe **configuração v3 reduzida** oficialmente suportada — sem MinIO (usando GCS), sem Redis
  próprio, ClickHouse embarcado ou substituído?
- Alguma **alternativa** que fale OTLP e sirva ao mesmo propósito (comparar execuções) mais
  barato, mantendo a compatibilidade com o SDK 4.x que o projeto já usa?

Registrar também: a região de hospedagem e a política de retenção de cada opção, porque o
comentário de `config.py` sobre `langfuse_host` transforma isso numa decisão de princípio, não
só de preço.

## Context

Subagente de research disparado em 2026-09-07. Achados em
`.scratch/enxame-fase-7-nuvem/research/04-onde-hospedar-o-langfuse.md`.

## Answer

Resolvido em 2026-09-07. Documento em
`.scratch/enxame-fase-7-nuvem/research/04-onde-hospedar-o-langfuse.md`.

**A suspeita do ticket estava certa, e é pior do que parecia.** A `e2-micro` do tier
sempre-gratuito está descartada com prova: ela dá 0,25 vCPU e **1 GB**, enquanto o Langfuse
publica **2 CPU / 8 GiB só para o ClickHouse**, **25,5 GiB** somando os seis componentes, e
*"4 cores e 16 GiB"* na própria página do docker-compose. O free tier entrega ~1/25 do conjunto.

**A menor VM que comporta de verdade é uma `e2-standard-4`: ≈ US$ 111/mês em us-central1 e
≈ US$ 174/mês em São Paulo** (com 100 GiB de disco balanceado e IPv4; E2 não tem desconto por uso
sustentado, então é preço cheio). Isso é **mais caro que todo o resto do deploy somado** — o
ticket 01 mostrou que o repouso do Cloud Run é zero e o ticket 02 põe o banco em ~$7,67.

**E o ClickHouse não escala a zero:** servidor de longa duração, obrigatório em todo deployment,
sem substituto e sem modo embarcado, por citação direta da documentação. Numa VM são 730 h/mês
faturadas com ou sem tráfego.

**Langfuse Cloud tem free real** — Hobby, US$ 0, **50k unidades/mês, 30 dias de retenção, 2
usuários**; Core US$ 29 (100k, 90 dias). Unidade = trace + observation + score, incluindo o que o
próprio Langfuse gera. **Mas não existe região no Brasil** — só Oregon, Irlanda e Tóquio. Toda
opção Cloud colide com o comentário de `config.py` e com o argumento de LGPD do ADR 0001; a única
que mantém dado no Brasil é a VM em `southamerica-east1`, que é a de US$ 174.

**Redução possível do v3 é uma só:** MinIO → GCS nativo, de 6 para 5 contêineres e de 25,5 para
21,5 GiB. ClickHouse, Redis, blob store, Postgres, web e worker são todos obrigatórios.

**Armadilha nova, que o ticket não previu:** no self-hosted OSS a **política de retenção é feature
Enterprise**, e o default é armazenar indefinidamente. O disco cresce para sempre sem licença
paga, cujo preço não é publicado.

**Alternativa que responde à mesma pergunta mais barato:** Arize Phoenix self-hosted — **um**
contêiner, OTLP nativo, SQLite ou Postgres. Grafana Cloud (50 GB/mês free) e Honeycomb (20M
eventos free) recebem os spans mas não fazem custo por agente.

**O ponto que decide "manter o SDK 4.x e trocar o backend" ficou NÃO CONFIRMADO:** a documentação
mostra que dá para anexar um `OTLPSpanExporter` ao TracerProvider global e que *"all spans go to
all destinations"*, mas nada diz se `Langfuse(...)` opera sem um servidor Langfuse alcançável.
É um protótipo curto, e ele decide o ticket 18.

Nota lateral: o servidor Langfuse já está em **v4** (2026-08-17, exige ClickHouse ≥ 25.12) e o
compose deste repo fixa v3 + ClickHouse 24.3.
