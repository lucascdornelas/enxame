# 01: Custo e limites reais do Cloud Run

**Type:** research
**Status:** resolved
**Blocked by:** None

## Question

Quanto custa, e o que aguenta, um serviço Cloud Run configurado para escalar a zero — nos
termos exatos que os tickets 08–14 vão precisar?

O que precisa voltar com fonte primária (documentação da Google, tabela de preços oficial):

- **Custo em repouso** com `min-instances=0`: é literalmente zero, ou há cobrança de base por
  serviço, por revisão, ou por Artifact Registry?
- **Cold start**: ordem de grandeza para um contêiner Python/FastAPI e para um Node. O que
  `startup CPU boost` muda, e o que custa.
- **CPU throttling fora de request.** Esta é a decisiva para o ticket 09: por padrão o Cloud Run
  corta CPU quando não há request em voo. Um worker Celery consumindo de um broker é trabalho
  *fora* de request — ele roda? Sob que configuração (`cpu-always-allocated`), e quanto custa
  ela em repouso? Se CPU sempre alocada não escala a zero, o modelo de worker de hoje não existe
  no Cloud Run e o ticket 09 precisa saber disso.
- **Timeout de request**: máximo suportado, e o que acontece com uma conexão SSE aberta por mais
  tempo que isso. O `/api/stream/[runId]` de hoje segura a conexão enquanto a run durar, e o
  `run_soft_time_limit` é 600s.
- **Limite de tamanho de request** (upload). `document_max_bytes` é 20 MiB.
- **Concorrência por instância** e como ela interage com pool de conexão de banco.
- **Cloud Run Jobs**: preço e forma de execução — candidato a rodar `alembic upgrade head`
  (ticket 13).
- **Firebase Hosting**: custo do tier gratuito, e como funciona o rewrite de caminho para um
  serviço Cloud Run no mesmo domínio (tickets 15 e 17).

Não recomendar arquitetura. Levantar fatos com data e link; preços mudam, e o documento precisa
dizer quando foi lido.

## Context

Subagente de research disparado em 2026-09-07. Achados em
`.scratch/enxame-fase-7-nuvem/research/01-custo-e-limites-do-cloud-run.md`.

## Answer

Resolvido em 2026-09-07. Documento completo, com índice de fontes e uma seção do que ficou sem
confirmação, em `.scratch/enxame-fase-7-nuvem/research/01-custo-e-limites-do-cloud-run.md`.

**Os quatro achados que decidem coisa:**

1. **Repouso é literalmente zero** com cobrança por request e `min-instances=0`: instância ociosa
   que não é mínima não é cobrada, e não há taxa por serviço nem por revisão. O único custo fixo
   é o Artifact Registry, com 0,5 GiB grátis por conta de faturamento e ~$0,10/GiB-mês depois.
   O critério "custo fixo com zero clientes" do mapa é atingível.
2. **O modelo de worker de hoje não existe num Cloud Run *service*** (ticket 09). CPU fora de
   request só existe com cobrança por instância, e mesmo assim a instância morre em até 15
   minutos sem request — e **mensagem no broker não acorda o serviço**, só request HTTP acorda.
   Manter um worker vivo exige `min-instances >= 1`, o que custa ~$49,93/mês (1 vCPU/512 MiB,
   us-central1) e é a definição de não escalar a zero. Existe recurso dedicado — *worker pools*,
   pull-based e mais barato por vCPU-s — mas sem autoscaling nativo: escala manual.
3. **Firebase Hosting corta request em 60 segundos**, com 504, sem exceção documentada para
   streaming. O Cloud Run aceita até 60 minutos, mas SSE roteado *através* de um rewrite do
   Hosting morre em 60s. Atinge os tickets 10, 15 e 17 diretamente.
4. **Timeout do Cloud Run**: padrão 300s, máximo 3600s, e o startup conta contra ele. Os 600s de
   `run_soft_time_limit` cabem, mas exigem elevar o timeout explicitamente. SSE aberto conta como
   request em voo, então tem CPU alocada sem precisar de configuração especial — e é cobrado.

**Dois itens menores que fecham perguntas abertas:** upload de 20 MiB cabe (limite de 32 MiB em
HTTP/1, sem limite em HTTP/2), o que resolve um item da névoa do mapa; e um Cloud Run Job para
`alembic upgrade head` custa ~$0,00114 por execução, cobrança mínima de um minuto (ticket 13).

**Duas armadilhas registradas:** healthcheck probes **forçam** cobrança por instância, o que
anula o custo-zero por acidente; e não há número oficial de cold start por runtime — a Google só
publica teto de 4 minutos e "até 50% de redução com CPU boost", esse último documentado apenas
para Java. Qualquer estimativa de cold start neste mapa é medição nossa, não fato citável.
