# Enxame Plataforma v3.0 — Da Automação Operacional à Plataforma de Agentes em Canais

`wayfinder:map`

## Destination

Uma **Especificação de Arquitetura de Plataforma (v3.0)** e Roadmap Estrutural de Entrega que consolida o `enxame` como uma plataforma de agentes operacionais com suporte a múltiplos **Workspaces**, canais de mercado (WhatsApp, Telegram, Zendesk, CRM), ciclo de memória/autoaperfeiçoamento (HITL) e exportação para código próprio (escape hatch).

O mapa termina quando todas as decisões de modelo de dados, camadas de mensageria, memória e empacotamento estiverem resolvidas, permitindo a transição direta para `/to-spec`.

## Notes

**Domínio.** Plataforma para criação, teste e operação de agentes em canais reais. Glossário em `CONTEXT.md`.
Conceitos-chave:
- **Workspace**: O espaço isolado do cliente/tenant. Nada vaza entre workspaces.
- **Canal** (Channel): Gateway de conexão com plataformas externas (WhatsApp, Telegram, Zendesk).
- **Conversa** (Thread): Histórico de diálogo persistente de um usuário/contato dentro de um Canal.
- **Servidor MCP**: Fonte externa padronizada de ferramentas e recursos via Model Context Protocol (transporte SSE/HTTP ou stdio isolado).
- **Blueprint**: Definição declarativa completa de um fluxo agêntico (templates pré-prontos de SDR, CS, etc.).

**Skills que toda sessão deve consultar.** `grilling` e `domain-modeling` por padrão. Tickets de `research` chamam a skill `research`.

**Premissas fixadas:**
- **Multi-tenancy nativo**: `workspace_id` em todas as tabelas de entidades com isolamento rígido.
- **Canais e Threads como primitivas de 1ª classe**: Não apenas webhooks efêmeros, mas gerenciamento de estado conversacional.
- **Ecossistema MCP**: Adoção do Model Context Protocol como padrão aberto para plugar bases externas de ferramentas (Postgres, GitHub, Slack, CRM) diretamente no Workspace.
- **Autoaperfeiçoamento seguro**: Memória episódica por contato + promoção curada de boas execuções para a Base de Conhecimento (humano no loop).
- **Escape Hatch**: Exportador declarativo para código autônomo LangGraph em Python quando o cliente atingir o limite da UI (prioridade final do roadmap).

## Decisions so far

- **[03 — APIs de Mensageria (WhatsApp e Telegram)](issues/03-pesquisa-apis-de-mensageria-whatsapp-e-telegram.md)**: WhatsApp Cloud API com System User Tokens permanentes, deduplicação por `wamid`, janela 24h e download autenticado de mídia; Telegram Bot API com webhook via `secret_token`, limites de taxa (30 msg/s global, 1 msg/s chat) e player de voz nativo com OGG OPUS; isolamento de credenciais por workspace com rota dedicada para Telegram e lookup por `phone_number_id` no WhatsApp. Relatório completo em `research/03-pesquisa-apis-de-mensageria-whatsapp-e-telegram.md`.
- **[04 — Conectores Zendesk e Intercom](issues/04-pesquisa-conectores-zendesk-e-intercom.md)**: Zendesk Support API com Triggers/Liquid e HMAC-SHA256 (`X-Zendesk-Webhook-Signature`), API Token e OAuth 2.0, comentários públicos vs notas internas privadas (`public: false`) para modo piloto seguro, e prevenção de loops por tags/origem; Intercom API (v2.16) com tópicos centralizados e HMAC-SHA1 (`X-Hub-Signature`), SLA crítico de 5s para ACK de webhook, alternância de resposta pública (`message_type: "comment"`) e nota privada (`message_type: "note"`), e handoff humano nativo via reatribuição (`manageconversation`). Relatório completo em `research/04-pesquisa-conectores-zendesk-e-intercom.md`.
- **[Especificações da v3.0 Publicadas](../)**:
  - Spec 1: [Multi-tenancy e Isolamento de Workspaces](../enxame-v3-01-workspaces/spec.md) (Concluída - 5 tickets implementados e commitados)
  - Spec 2: [Camada de Canais, Conversas (Threads) e Ferramentas MCP](../enxame-v3-02-canais-threads-mcp/spec.md) (Refinada - 5 tickets publicados em `.scratch/enxame-v3-02-canais-threads-mcp/issues/`)
  - Spec 3: [Memória de Longo Prazo e Autoaperfeiçoamento HITL](../enxame-v3-03-memoria-autoaperfeicoamento/spec.md) (`ready-for-agent`)
  - Spec 4: [Blueprints de Fluxos e Escape Hatch para LangGraph](../enxame-v3-04-blueprints-escape-hatch/spec.md) (`ready-for-agent`)

## Not yet specified

Em escopo, mas aguardando avanço da fronteira para detalhamento em ticket:

- **Sistema de Billing e Limites de Cota por Workspace**: Tarifação por uso de LLM, número de mensagens de canal e retenção de memória.
- **Inbox Operacional no Frontend (Handoff Humano em Tempo Real)**: Interface web para operadores humanos acompanharem as conversas em andamento e assumirem o controle do agente.
- **Marketplace Público / Galeria de Blueprints**: Mecanismo de distribuição, versionamento e catálogo comunitário de soluções agênticas prontas.

## Out of scope

- Plataforma no-code de arrastar caixinhas estilo Zapier (o foco continua sendo declarativo, direto e auditável).
- Fine-tuning próprio ou treinamento de modelos de base na infraestrutura do Enxame.
- Suporte a canais legados sem API oficial pública ou que dependam de emulação de navegador não oficial (ex: Baileys / WhatsApp não oficial).
