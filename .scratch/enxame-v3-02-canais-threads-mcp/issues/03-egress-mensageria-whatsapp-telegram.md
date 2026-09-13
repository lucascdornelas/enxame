# 03: Egress de Mensagens e Pipeline Conversacional (WhatsApp & Telegram)

**What to build:** Conectar o recebimento de mensagens nos canais WhatsApp e Telegram à execução do agente com injeção do histórico de turnos anteriores e envio automático da resposta do agente ao usuário final no aplicativo de mensageria.

**Blocked by:** 02: Ingress de Webhook, Deduplicação Idempotente e Gestão de Threads

**Status:** ready-for-agent

- [ ] Adaptador de envio HTTP para WhatsApp Cloud API (`POST /v20.0/{phone_number_id}/messages`) com suporte a texto simples e respeito à janela de 24h.
- [ ] Adaptador de envio HTTP para Telegram Bot API (`sendMessage` e suporte a formato Markdown).
- [ ] Tarefa assíncrona Celery `process_channel_message`:
  - Carrega a conversa ativa e monta o histórico dos últimos turnos da `Thread` como contexto no prompt do agente.
  - Instancia e executa o agente no runtime do Enxame.
  - Grava a resposta gerada pelo agente como mensagem `outbound` na `Thread`.
  - Despacha a mensagem para o contato de destino através do adaptador de canal apropriado.
- [ ] Teste de ponta a ponta simulando um diálogo de múltiplos turnos: envio de mensagem 1, resposta do agente, envio de mensagem 2 confirmando que o agente lembra do turno anterior e despacho ao mock da API do canal.
