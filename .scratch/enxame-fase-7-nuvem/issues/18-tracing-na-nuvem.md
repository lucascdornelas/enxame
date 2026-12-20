# 18: Tracing na nuvem — entra ou fica só local

**Type:** grilling
**Status:** open
**Blocked by:** 04

## Question

O Langfuse sobe junto com a nuvem, e com qual hospedagem?

O tracing está **em escopo** por decisão explícita ao cartografar. O que o ticket 04 vai trazer
provavelmente aponta para um conflito: ClickHouse não escala a zero, então tracing self-hosted
tende a ser a maior linha de uma fatura que, fora isso, é quase nada.

O que decidir, com os números na mão:

- **Langfuse Cloud, VM dedicada, ou não subir na nuvem** (mantendo o profile só no compose).
- **Se for Langfuse Cloud, responder ao comentário do `config.py`.** Ele deixa `langfuse_host`
  sem default de propósito, e diz por quê: *"CA1 says nothing leaves the operator's machine
  unless they choose it: a default here would make forgetting one line the difference between
  local telemetry and every prompt this platform runs being posted to a third party."* Num
  deploy que já roda na GCP o argumento enfraquece, mas não some, e o ADR 0001 sustenta um
  argumento de LGPD que depende de onde os prompts param.
- **Tracing intermitente.** Se o custo dominar, ligar só quando houver comparação a fazer. Já é
  possível sem código: as três variáveis são opcionais juntas, e `adapters.tracing` não constrói
  handler nenhum sem elas. Confirmar que ligar e desligar não perde nada além dos traces do
  período desligado.
- **Retenção**: quanto tempo de trace basta, e o que isso muda no preço.

## Context (do ticket 04, resolvido em 2026-09-07)

Desbloqueado. O conflito que o ticket antecipava se confirmou, com números:

- **Self-hosted custa mais que todo o resto do deploy somado.** Menor VM que comporta o conjunto
  v3 é uma `e2-standard-4`: **≈$111/mês** em us-central1, **≈$174/mês** em São Paulo. Contra
  ~$7,67 do banco e $0 do Cloud Run em repouso.
- **ClickHouse não escala a zero**, é obrigatório, não tem substituto nem modo embarcado.
- **Langfuse Cloud Hobby é grátis** (50k unidades/mês, 30 dias, 2 usuários) — mas **não tem
  região no Brasil** (Oregon, Irlanda, Tóquio). A única opção que mantém dado no Brasil é a VM de
  ≈$174.
- **Armadilha:** no self-hosted OSS a política de retenção é feature Enterprise e o default é
  guardar indefinidamente — o disco cresce para sempre.
- **Alternativa de um contêiner:** Arize Phoenix self-hosted, OTLP nativo, SQLite ou Postgres.

**Antes de decidir, rode o protótipo curto que o research identificou:** ficou NÃO CONFIRMADO se
o SDK Langfuse 4.x opera sem um servidor Langfuse alcançável, anexando um `OTLPSpanExporter` ao
TracerProvider global. Se operar, "manter o SDK e trocar o backend" vira a opção óbvia e barata.
Se não operar, a escolha é entre Langfuse Cloud (dado fora do Brasil) e trocar de SDK.

Nota: o servidor já está em v4 (2026-08-17, exige ClickHouse ≥25.12) e o compose fixa v3 +
ClickHouse 24.3. Subir na nuvem é ocasião para decidir se acompanha a versão.
