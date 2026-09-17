# 02: Transmissão em Tempo Real do Inbox via SSE

**What to build:** Conectar o Inbox operacional (`/threads`) a um canal Server-Sent Events (SSE) suportado por Redis Pub/Sub, fazendo com que novas mensagens recebidas de contatos, respostas de agentes e alterações de status apareçam instantaneamente na tela do operador sem recarregar a página (F5), acompanhadas de badge visual e notificação sonora sutil de nova mensagem.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Barramento de eventos no Redis com chave `workspace:{workspace_id}:threads` recebendo publicações de eventos (`thread_updated`, `message_created`) disparadas nos webhooks de entrada e no término do pipeline Celery/egress.
- [ ] Endpoint FastAPI `GET /api/v1/threads/stream` utilizando `sse-starlette` com autenticação, validação de permissões de workspace e heartbeat para manter a conexão aberta.
- [ ] Hook React `useThreadEvents(workspaceId)` na aplicação web consumindo o stream SSE via `EventSource`, com reconexão automática com backoff exponencial em caso de instabilidade.
- [ ] Atualização em tempo real da listagem de conversas no Inbox (`/threads`) ao receber evento de nova mensagem ou nova conversa, reposicionando a conversa no topo.
- [ ] Atualização em tempo real do painel de chat ativo quando uma nova mensagem pertencer à conversa atualmente aberta.
- [ ] Indicador visual (badge sutil) e notificação sonora configurável quando uma nova mensagem chegar.
- [ ] Testes de integração para a rota SSE validando o recebimento contínuo de eventos por workspace e testes de renderização dinâmica no Inbox.
