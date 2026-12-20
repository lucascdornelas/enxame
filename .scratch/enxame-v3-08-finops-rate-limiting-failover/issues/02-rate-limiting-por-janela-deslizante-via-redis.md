# 02: Rate Limiting por Janela Deslizante via Redis

**What to build:** Proteger a infraestrutura do Enxame e as contas conectadas aos canais (WhatsApp, Telegram) contra sobrecargas, rajadas acidentais e ataques DoS. Implementa um limitador de taxa (Rate Limiter) em janela deslizante (sliding window) no Redis baseado no limite por minuto configurado por Workspace e por Canal. Requisições que ultrapassarem o teto são rejeitadas imediatamente na borda com HTTP 429 Too Many Requests e cabeçalho `Retry-After`, sem consumir fila de execução do Celery.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Campo de configuração `rate_limit_per_minute: int` (default 60) no modelo de `workspaces` e opcionalmente por `channels`.
- [ ] Módulo utilitário `enxame.adapters.rate_limiter`:
  - Algoritmo de janela deslizante utilizando comandos atômicos do Redis (ex: sorted sets `ZADD` / `ZREMRANGEBYSCORE` / `ZCARD`).
  - Identificação de chaves por workspace e por canal/contato de origem (`ratelimit:ws:{workspace_id}` e `ratelimit:chan:{channel_id}`).
- [ ] Middleware ou dependência FastAPI nos webhooks de entrada de canais (`/api/v1/channels/{channel_id}/webhook`):
  - Consulta o limite disponível no Redis antes de normalizar ou enfileirar o payload.
  - Em caso de estouro, retorna HTTP 429 com cabeçalhos `Retry-After` e `X-RateLimit-Limit`.
- [ ] Registro de métrica de taxa rejeitada para auditoria e exibição em painel.
- [ ] Testes de integração simulando envios em lote que excedem o limite por minuto e certificando a resposta HTTP 429 e a liberação após expiração da janela.
