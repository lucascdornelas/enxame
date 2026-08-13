# enxame — Fase 2 (Gatilhos): verificação

**Data:** 13/08/2026. Registro do que foi construído, do que foi verificado ao vivo, e dos
defeitos que a verificação expôs.

Plano executado: `superpowers/plans/2026-08-13-enxame-fase-2-gatilhos.md`. Entregas F2.1 a
F2.6 da §8.1 da spec.

---

## O que entrou

| Entrega | Onde |
| --- | --- |
| F2.1 — task `tick`: agendamento e varredura de órfãs | `services/trigger_scheduler.py`, `tasks/beat.py`, serviço `beat` no compose |
| F2.2 — ingress de webhook com idempotência | `api/routes/hooks.py`, `services/trigger_firing.py` |
| F2.3 — `POST /triggers/{id}/fire` | `api/routes/triggers.py` |
| F2.4 — `agent_completion` com `parent_run_id`, `chain_depth` e guardas | `services/chaining.py`, `tasks/chaining.py` |
| F2.5 — retentativa com backoff e soft time limit | `tasks/runs.py`, `services/run_executor.py` |
| F2.6 — tela `/triggers` com preview de cron e visualização da cadeia | `apps/web/src/app/triggers/`, `src/lib/chains.ts` |

Além do escopo da fase, e por decisão registrada no plano: `PATCH /agents/{id}` (status,
`paused_reason`) e `PATCH /tools/{id}` (`enabled`) — os primeiros `PATCH` da base, item 2 do
doc de melhorias. Continuam de fora: paginação com cursor em `/runs` (item 6) e edição/
versionamento de agentes (item 7).

## Decisões que o plano fechou

| # | Decisão | Origem |
| --- | --- | --- |
| D1 | Chave de idempotência: header `Idempotency-Key`, senão SHA-256 do corpo | spec §6.3 |
| D2 | `WEBHOOK_MAX_BODY_BYTES` = 1 MiB, aplicado durante a leitura do stream | spec §6.3 |
| D3 | Token na URL fica, com redação no log e rota de regeneração | plano |

**Consequência de D1, que ninguém vai lembrar em seis meses:** com o hash do corpo como
fallback, um reenvio legítimo com o mesmo corpo é engolido. Quem precisa de segunda execução
manda `Idempotency-Key`. Está escrito no módulo e coberto por teste nos dois sentidos.

### Três desvios da spec, deliberados

1. **Sem `CREATE TYPE ... AS ENUM`.** A §4.4 pede `trigger_type` e `run_status[]`; a Fase 1
   gravou `runs.status` como texto. Um enum novo criaria duas grafias do mesmo vocabulário e
   um `ALTER TYPE` a cada status. Ficou `TEXT` com `CHECK` e `TEXT[]` com `CHECK` de
   pertinência — mesma garantia, mesma consistência.
2. **Uma migração só (`0002`)** com a tabela e as quatro colunas novas de `runs`. Aditivas,
   mesma release, um `downgrade` testado uma vez.
3. **`SoftTimeLimitExceeded` por injeção.** `services/` não importa Celery; o executor recebe
   os tipos de interrupção pelo construtor e `tasks/runs.py` injeta.

## Dívida da Fase 1 que foi paga

Uma execução deixada em `running` por um worker morto era recusada por **toda** reentrega,
para sempre, porque `claim` só aceita `pending`. A varredura da §3.6b existe agora
(`sweep_orphan_runs`, `failed` com `worker_lost`, corte em 2× `RUN_SOFT_TIME_LIMIT`) e roda
a cada tick. Era a coisa mais próxima de dado corrompido que o sistema tinha.

---

## Verificação

**Suítes.** 562 testes unitários, 42 de integração, 109 no frontend. `ruff check`,
`ruff format --check`, `tsc --noEmit`, `eslint` e `next build` limpos.

**Migração.** `alembic upgrade head` e `alembic downgrade -1` contra o Postgres do compose,
verificando que `runs` volta exatamente à forma da Fase 1 e que `triggers` some.

**Concorrência, com duas sessões de verdade.** Dois ticks simultâneos disparam um gatilho
vencido **uma** vez (`FOR UPDATE SKIP LOCKED`); duas entregas simultâneas do mesmo corpo de
webhook criam **uma** execução (índice único).

**Ponta a ponta, com a pilha de pé e contra o Gemini real:**

- gatilho cron de 1 em 1 minuto → execuções nasceram sozinhas, com `next_run_at` avançando um
  minuto por vez e sem deriva;
- `curl -X POST` no endpoint do webhook → 202, input interpolado (`New order A-1 from Ana.
  Missing: `), payload bruto gravado como passo `note` e o placeholder ausente registrado como
  aviso na timeline;
- **reenvio do mesmo corpo → 200 com o mesmo `run_id`, e nenhuma segunda execução**;
- token desconhecido → 404 com a mesma frase de um gatilho desabilitado;
- `agent_completion` → elo nasceu com `parent_run_id` preenchido e `chain_depth = 1`;
- cadastro que fecha um ciclo → 201 **com aviso** nomeando o caminho
  (`phase2-notifier → phase2-ticker → phase2-notifier`);
- `docker compose logs api | grep <token>` → **zero ocorrências**; o log de acesso mostra
  `POST /hooks/{token}`.

---

## Defeitos que a verificação expôs

### 1. `MissingGreenlet` no caminho de idempotência do webhook

`fire` lia `trigger.id` **depois** do `session.rollback()` que o `IntegrityError` obriga. O
rollback expira toda instância da sessão, então o atributo virava um lazy load — e um lazy
load em código async levanta `MissingGreenlet` de dentro do SQLAlchemy, sem nomear nada que
leve ao ponto certo. Só aparece no reenvio, que é o caminho que a idempotência existe para
tratar.

**Corrigido** lendo os campos do gatilho num `_TriggerFacts` antes de qualquer escrita.
Exposto pelo teste de integração do reenvio simultâneo — nenhum teste com dublê o
alcançaria, porque um dublê não expira nada.

### 2. `dict(result)` sobre um `Result` do SQLAlchemy — 500 ao cadastrar um ciclo

`_names` montava o mapa de nomes com `dict(result)`. Um `Result` tem método `keys()`, então
`dict()` toma o caminho de *mapping* em vez do de iterável e levanta
`'ChunkedIteratorResult' object is not subscriptable`. Chegou como **500** ao registrar o
gatilho que fecha o ciclo.

**Corrigido** com uma comprehension. O caso é instrutivo por outro motivo: o teste unitário
passava porque o dublê de sessão **não tem** `keys()` — o dublê respondeu a iteração que o
código esperava e afirmou uma coisa que o banco não faz. Há agora um teste de integração
sobre `describe_cycle` exatamente para que o dublê não responda de novo pelo banco.

### 3. `RunOut` não publicava as colunas de cadeia

`parent_run_id` é descrito no plano como o que torna a cadeia auditável de ponta a ponta, e
não havia como lê-lo pela API — a cadeia existia só no banco. `trigger_id`, `parent_run_id` e
`chain_depth` entraram no `RunOut`, e a página da execução mostra o elo com link para a
execução que a originou. `idempotency_key` **não** entrou: pode ser um valor escolhido pelo
emissor.

---

## O que a verificação mostrou sobre custo

Uma execução encadeada falhou com `RESOURCE_EXHAUSTED`: o free tier do Gemini permite 20
requisições por dia no modelo configurado, e o cron de 1 em 1 minuto mais o encadeamento
consumiram a cota em minutos. Não é defeito — é a observação que o item 8 do doc de melhorias
antecipou, vista ao vivo: **com gatilhos, o gasto deixa de ser proporcional a cliques e passa
a ser proporcional ao tempo.** O primeiro sinal de um agendamento mal configurado foi uma
falha de cota, não um número na tela.

Nesta fase o `MAX_CHAIN_DEPTH` (padrão 5) é a **única** barreira contra um encadeamento
cíclico; o teto de custo mensal é da Fase 4. Isso está dito no `.env.example`, no aviso de
ciclo do cadastro e na visualização da cadeia.

---

## Próximo, em ordem de urgência

1. **Custo por execução** (item 8): `runs.cost_cents` continua sem escritor. Era urgência
   prevista para "o dia em que o primeiro cron entrar em produção"; esse dia foi hoje.
2. **Paginação em `/runs`** (item 6): o cap global de 50 sem cursor. Um cron de 1 em 1 minuto
   preenche a lista em menos de uma hora, e a verificação acima já a deixou ilegível.
3. **Validar `model` contra o provedor** (item 3): continua aceitando 201 e falhando na
   primeira execução — apareceu de novo no log desta verificação, com `gemini-2.5-pro`.
4. **Harness de componente no frontend** (item 4): a tela `/triggers` acrescentou dois
   componentes cliente sem teste de renderização; o que é testável mora em `src/lib/`.
