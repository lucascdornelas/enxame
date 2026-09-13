# 20: O que um fork SaaS teria que refazer

**Type:** grilling
**Status:** open
**Blocked by:** 05, 08, 09, 11, 15

## Question

A camada (2) do destino. Se alguém forkar este repositório para construir o SaaS multi-tenant,
o que desta migração serve, o que atrapalha, e o que é caro de reverter?

Não é roadmap deste código: multi-tenancy, papéis, cobrança e onboarding **nunca** entram aqui.
É relatório de direção, escrito para quem começar o fork.

O que precisa responder, decisão por decisão tomada neste mapa:

- **Instância gerenciada por cliente x multi-tenant com `tenant_id`.** Recomendar uma, com os
  números de custo dos tickets 01, 02 e 03. O ADR 0001 rejeita Zendesk AI e Salesforce Einstein
  justamente por serem *"SaaS multi-tenant — reintroduz a dependência de dados saindo do
  ambiente da empresa"*, e vende self-hosted single-tenant como resposta a LGPD. Multi-tenant
  com dados fiscais de vários clientes na mesma tabela destrói esse diferencial; instância por
  cliente o preserva, e só é economicamente viável porque um Cloud Run parado custa zero.
- **O que cada decisão do mapa custa a reverter.** Sessão stateless, forma da fila, provedor de
  banco, BFF morto ou vivo: para cada uma, se um fork mudaria fácil ou se ela é estrutural.
- **Chaves de LLM por cliente.** Hoje são variáveis de processo, uma por deploy. Instância por
  cliente mantém isso funcionando sem mudança; multi-tenant obriga a movê-las para o banco,
  cifradas. É o exemplo mais claro de decisão que a forma de tenancy resolve sozinha.
- **O que o fork herda de bom.** O teto de custo por agente com auto-pausa (§5.5) já existe, e é
  a primitiva sem a qual um SaaS de agentes perde dinheiro no cliente que mais usa. Os ports de
  `domain/protocols.py` também.
- **O que falta e não é infraestrutura.** O ADR 0001 chama a ausência de passo de aprovação
  humana de *"a limitação mais relevante deste ADR para uso em produção"*. Um fork que venda
  para backoffice e emissões esbarra nisso antes de esbarrar em tenancy.
