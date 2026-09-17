# 03: Handoff Humano Bidirecional (Assumir, Responder e Devolver)

**What to build:** Permitir que operadores de atendimento humano assumam o controle de uma conversa em andamento no Inbox (`/threads`). Ao assumir o atendimento, a automação do agente de IA é pausada para aquela conversa específica, um campo de envio de resposta é liberado no rodapé do chat para o operador digitar e despachar mensagens diretamente ao cliente (com autoria `operator`), e um botão de devolução permite reativar a IA quando o caso estiver resolvido.

**Blocked by:** 02: Transmissão em Tempo Real do Inbox via SSE

**Status:** ready-for-agent

- [ ] Campo `assigned_to` (`"agent"` | `"human"`, default `"agent"`) adicionado à entidade `threads` e exposto nos schemas da API.
- [ ] No processamento de webhooks de entrada (`channel_webhooks.py` / `channel_webhook.py`): quando uma nova mensagem chegar para uma thread com `assigned_to == "human"`, ela é gravada no banco mas a tarefa Celery de execução autônoma do agente não é agendada.
- [ ] Endpoint `POST /api/v1/threads/{thread_id}/assign`: permite alterar a alçada da conversa para `"human"` ou `"agent"`, emitindo evento SSE de atualização de alçada.
- [ ] Endpoint `POST /api/v1/threads/{thread_id}/reply`: recebe o texto e anexos digitados pelo operador humano, grava a mensagem com `direction="outbound"` e `role="operator"`, e despacha via conector de egress do canal.
- [ ] Interface do Chat no Inbox (`/threads`):
  - Botão de ação no cabeçalho: **"Assumir Atendimento"** (quando em modo agent) e **"Devolver ao Agente"** (quando em modo human).
  - Campo de digitação de texto com botão de envio no rodapé do chat, ativado exclusivamente quando a conversa estiver assumida por humano.
  - Balões de mensagem com identificação visual clara de autoria: diferenciando mensagens automáticas do robô vs mensagens enviadas pelo operador humano.
  - Marcador na linha do tempo registrando os momentos em que a conversa foi assumida ou devolvida pelo operador.
- [ ] Testes automatizados cobrindo a transição de alçada, o bloqueio do pipeline do agente durante modo humano e o despacho de resposta com autoria de operador.
