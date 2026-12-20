# 01: Suporte a Canais Sandbox e Desvio de Egress

**What to build:** Permitir a criação e edição de canais de mensageria marcados como modo Sandbox (`is_sandbox: true`). Quando um canal estiver em modo sandbox, qualquer mensagem de saída despachada para ele (seja gerada por um agente ou por um operador) pula as requisições HTTP externas para APIs de terceiros (Meta Graph API, Telegram Bot API, Zendesk, Intercom), grava o turno normalmente no histórico da conversa e publica o evento no barramento de eventos do workspace, viabilizando testes locais sem dependências externas.

**Blocked by:** None (can start immediately)

**Status:** closed

- [x] Campo `is_sandbox: bool` (default `false`) suportado no modelo de dados de Canais e nas validações de schema da API.
- [x] Interface de Canais (`/channels`): opção/switch visual para marcar um canal como "Modo Sandbox / Ambiente de Teste", com badge identificador na listagem de canais.
- [x] No serviço de despacho de saída (`services.channel_egress`), detecção de `channel.is_sandbox`:
  - Bypass completo de chamadas HTTP externas para APIs da Meta, Telegram, Zendesk ou Intercom.
  - Registro com sucesso do turno de saída na tabela `thread_messages`.
  - Emissão de evento de mensagem de saída no canal interno do Redis.
- [x] Testes unitários e de integração validando que mensagens enviadas para canais sandbox não acionam clientes HTTP e persistem o turno com status entregue.
