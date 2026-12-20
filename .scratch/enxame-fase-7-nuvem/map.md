# Fase 7 — o enxame na nuvem, com acesso restrito

`wayfinder:map`

## Destination

Um documento único, em duas camadas.

**(1) Decidido e construível.** A arquitetura do `enxame` rodando na GCP com custo próximo de
zero em repouso, acesso restrito por Google OAuth + whitelist de e-mails, e o frontend
reescrito em Vite sobre Firebase Hosting. Sai daqui para `/to-spec` e vira código.

**(2) Direção, não decisão.** O relatório de o que um fork SaaS teria que refazer, e o que
desta migração é caro de reverter. Não é roadmap deste código — é insumo para uma releitura
do projeto noutro repositório.

O mapa termina quando não sobrar nada a decidir antes de alguém escrever a spec.

## Notes

**Domínio.** Plataforma self-hosted de automação operacional com agentes de IA. Glossário em
`CONTEXT.md`; a especificação é `docs/superpowers/specs/2026-08-09-enxame-design.md`, e o
`docs/adr/0001-...` decide a forma da arquitetura como produto de eficiência operacional.

**Skills que toda sessão deve consultar.** `grilling` e `domain-modeling` por padrão. Tickets
de `research` chamam a skill `research`.

**Premissas fixadas ao cartografar** (não reabrir sem motivo novo):

- Este repo continua **single-tenant, um operador confiável, estudo/portfólio**. O §1.1 da
  spec permanece verdadeiro. A whitelist **é** o auth definitivo daqui, não um estágio
  intermediário até algo maior.
- O SaaS vem de um **fork**. Multi-tenancy, papéis, cobrança e onboarding nunca entram neste
  repositório.
- `docker compose` **sobrevive** como ambiente de dev e de teste de integração (CA1, CA5).
  Toda decisão precisa funcionar dos dois lados.
- Serviço gerenciado da GCP é **permitido**, mas **atrás dos ports que já existem**
  (`domain/protocols.py`; P2 da spec: *"dependências externas ficam atrás de protocolos de
  domínio"*). O compose roda um adapter, a nuvem roda outro, e a divergência fica confinada.
- Auth é **portão na borda**: nenhuma entidade `Usuário` no domínio, nenhum `owner_id` em
  Agente/Ferramenta, nenhum termo novo esperado no `CONTEXT.md`.
- Critério de custo, em duas metades: **custo fixo com zero clientes** (a queima) e **custo
  marginal de um cliente parado**. Os números vêm dos tickets de research, não de palpite.

**Conflitos documentais que este mapa precisa resolver ao terminar:**

- A spec §1.3.2 lista `"Autenticação, multi-tenancy e cobrança"` e `"Deploy em nuvem; o alvo é
  docker compose local"` como fora de escopo. A emenda é cirúrgica: **autenticação entra**,
  **deploy em nuvem entra como segundo alvo**, e **multi-tenancy e cobrança continuam fora**.
- O ADR 0001 apoia o argumento de compliance em *"Self-hosted, single-tenant (§1.1)"*. Ele
  sobrevive: a instância continua sendo de um operador só. O que muda é onde ela roda.
- `config.py` deixa `langfuse_host` sem default **de propósito** — *"CA1 says nothing leaves
  the operator's machine unless they choose it"*. Qualquer decisão que aponte para Langfuse
  Cloud responde a essa linha explicitamente.

**A tensão central do mapa.** `tasks/beat.py` publica `tick` a cada 60s, e o `tick` faz três
coisas: dispara gatilhos cron vencidos, varre runs órfãos (`sweep_orphan_runs`) e varre
documentos travados (`sweep_stuck_documents`). Qualquer solução que acorde um serviço de
minuto em minuto destrói o custo-zero em repouso — e acorda o banco junto, matando o
scale-to-zero dele. "Barato" e "cron de resolução de minuto" são inimigos diretos.

## Decisions so far

<!-- uma linha por ticket resolvido: gist + link -->

- [01 Custo e limites reais do Cloud Run](issues/01-custo-e-limites-do-cloud-run.md) — repouso é
  zero de verdade com `min-instances=0`; **worker Celery não sobrevive num service** (broker não
  acorda instância; manter vivo custa ~$49,93/mês e é o oposto de escalar a zero); **Firebase
  Hosting corta request em 60s**, o que mata SSE via rewrite; timeout do Cloud Run vai a 3600s
  mas o padrão é 300s; upload de 20 MiB cabe.
- [02 Postgres com pgvector que escala a zero](issues/02-postgres-pgvector-que-escala-a-zero.md) —
  **inversão**: o `tick` de 60s mantém a Neon acordada 24/7 (~$19,35/mês contra ~$0,80 sem tick),
  o que torna o Cloud SQL `db-f1-micro` (~$7,67/mês) mais barato. A decisão do ticket 08 vale
  ~$18,55/mês. Sem pooler no tier barato: `max_connections` 25 contra pool 15 por processo — duas
  instâncias estouram.
- [03 Fila e agendamento na GCP](issues/03-fila-e-agendamento-preco-e-formato.md) — Upstash fala
  `SUBSCRIBE` em TCP e preserva os sete requisitos de `celery_app.py` por **$10/mês**; Cloud Tasks
  custa **$0** mas quebra os dois limites de tempo; Cloud Scheduler é grátis e aceita um minuto;
  **Pub/Sub descartado** para os dois papéis (ack deadline de 600s não cobre run de 660s; push não
  chega à instância que segura o SSE).
- [04 Onde hospedar o Langfuse](issues/04-onde-hospedar-o-langfuse.md) — `e2-micro` descartada com
  prova (1 GB contra 25,5 GiB do conjunto); menor VM real é `e2-standard-4`, **≈$111/mês
  (us-central1) ou ≈$174 (São Paulo)** — mais caro que todo o resto do deploy somado. ClickHouse
  não escala a zero. Langfuse Cloud Hobby é grátis (50k unidades, 30 dias) mas **não tem região no
  Brasil**. Alternativa de um contêiner: Arize Phoenix.

## Not yet specified

Em escopo, mas ainda sem forma suficiente para virar ticket:

- **Backup e retenção do banco.** O ADR 0001 já levanta que retenção não tem política definida
  e que backoffice/emissões tem exigência regulatória. Na nuvem a pergunta ganha um dono.
- **Observabilidade e logs fora do Langfuse.** `structlog` escreve em stdout; Cloud Logging
  captura de graça, mas retenção e custo não foram olhados.
- **O teto de custo por agente (§5.5) num beta com usuários reais.** A auto-pausa é rede de
  segurança de um operador; com terceiros usando, quem é avisado e quem retoma?

## Out of scope

Além do destino. Não graduam.

- **Faturamento, planos, onboarding e provisionamento automático** — são do fork SaaS.
- **Multi-tenancy, papéis e RBAC** — idem; a spec §1.3.2 os mantém fora deste repo.
- **Passo de aprovação humana.** O ADR 0001 chama de *"a limitação mais relevante deste ADR
  para uso em produção"*, e ele está certo — mas é primitiva nova da plataforma, não deploy.
- **Quebrar o `api` em serviços por domínio.** Decidido ao cartografar: são ~15 rotas sobre um
  schema só com transação compartilhada; quebrar multiplica custo fixo, latência e deploy na
  fase de zero clientes.
- **Auto-hospedagem como oferta ao cliente.** O compose é ambiente de dev, não produto
  instalável: OAuth na rede do cliente, ciclo de release e suporte de instalação são produto,
  e nenhum deles antes do primeiro cliente pagante.
