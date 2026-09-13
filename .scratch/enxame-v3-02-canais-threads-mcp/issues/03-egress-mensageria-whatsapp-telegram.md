# 03: Egress de Mensagens e Pipeline Conversacional (WhatsApp & Telegram)

**What to build:** Conectar o recebimento de mensagens nos canais WhatsApp e Telegram à execução do agente com injeção do histórico de turnos anteriores e envio automático da resposta do agente ao usuário final no aplicativo de mensageria.

**Blocked by:** 02: Ingress de Webhook, Deduplicação Idempotente e Gestão de Threads

**Status:** resolved

- [x] Adaptador de envio HTTP para WhatsApp Cloud API (`POST /v20.0/{phone_number_id}/messages`) com suporte a texto simples e respeito à janela de 24h.
- [x] Adaptador de envio HTTP para Telegram Bot API (`sendMessage` e suporte a formato Markdown).
- [x] Tarefa assíncrona Celery `process_channel_message`:
  - Carrega a conversa ativa e monta o histórico dos últimos turnos da `Thread` como contexto no prompt do agente.
  - Instancia e executa o agente no runtime do Enxame.
  - Grava a resposta gerada pelo agente como mensagem `outbound` na `Thread`.
  - Despacha a mensagem para o contato de destino através do adaptador de canal apropriado.
- [x] Teste de ponta a ponta simulando um diálogo de múltiplos turnos: envio de mensagem 1, resposta do agente, envio de mensagem 2 confirmando que o agente lembra do turno anterior e despacho ao mock da API do canal.

## Notas de implementação

- **Adaptação HTTP e Respeito a Janelas:**
  - WhatsApp: `send_whatsapp_message` verifica se `last_inbound_at` está dentro do limite de 24 horas antes do envio livre (`is_within_whatsapp_window`), evitando chamadas rejeitadas pela Meta.
  - Telegram: `send_telegram_message` envia primariamente com `parse_mode="Markdown"`; se o parser de entidades do Telegram recusar o markdown (código 400 com "can't parse entities"), um fallback automático reenvia o texto puro, garantindo que o usuário nunca fique sem resposta por defeitos de sintaxe do modelo.
- **Injeção de Histórico Conversacional no LangGraph:**
  - `LangGraphRuntime.stream` e `RunExecutor.execute` foram estendidos com o parâmetro opcional `messages: list[Any] | None = None`. Quando fornecido, o grafo do agente inicia com o histórico prévio completo de turnos (`HumanMessage`, `AIMessage`, `SystemMessage`), permitindo memória contextual entre turnos consecutivos da mesma `Thread`.
- **Rastreabilidade e Idempotência no Worker:**
  - `process_channel_message` cria um `RunRow` vinculado ao workspace e agente do canal, vinculando `inbound_msg.run_id` e gerando o `outbound_msg` na thread com o mesmo `run_id`.
  - Caso um turno já possua `run_id`, reentregas da fila Celery são ignoradas imediatamente, evitando processamentos duplicados.
- **Suíte de Testes:**
  - `test_channel_egress.py`: 6 testes cobrindo envio WhatsApp, janela de 24h, erros de API Meta, envio Telegram com Markdown, fallback de Markdown e roteamento de despacho.
  - `test_channel_pipeline.py`: 6 testes simulando pipeline conversacional multi-turnos completo em WhatsApp e Telegram, verificação de retenção de contexto no turno 2, canais pausados, agentes inativos e mensagens já processadas.

## Resultado

- Backend unit: **995 passed** (981 antes; +14).
- `ruff check` e `ruff format` limpos.

