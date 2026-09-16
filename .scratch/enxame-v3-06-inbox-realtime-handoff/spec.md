# Especificação: Inbox em Tempo Real (SSE) e Intervenção Humana (Handoff)

Status: ready-for-agent

## Problem Statement

Atualmente, o Inbox operacional de conversas (`/threads`) opera sob um modelo estático de requisições HTTP:
1. **Ausência de Tempo Real**: Quando um contato externo envia uma nova mensagem via WhatsApp, Telegram, Zendesk ou Intercom, o operador na interface web não é notificado e não visualiza o novo turno sem recarregar manualmente a tela (F5) ou trocar de conversa.
2. **Impossibilidade de Intervenção Humana (Handoff Operacional)**: Os agentes respondem de forma 100% autônoma ou postam apenas rascunhos internos. Se um atendimento desandar, se o cliente solicitar um atendente humano ("falar com atendente") ou se o operador perceber uma resposta inadequada, não há como assumir o controle da conversa pela interface web, enviar uma mensagem diretamente ao canal externo e pausar o agente temporariamente.
3. **Falta de Suporte a Mídia**: Mensagens contendo áudios de voz (comuns em WhatsApp/Telegram) e fotos são exibidas apenas como texto cru ou links estáticos, sem reprodutor de áudio integrado ou pré-visualização de imagem.

## Solution

Profissionalizar o Inbox operacional (`/threads`) transformando-o em um canal de atendimento ao vivo com três capacidades essenciais:
1. **Transmissão em Tempo Real via Server-Sent Events (SSE)**:
   - Endpoint `/api/v1/threads/events` transmitindo atualizações em tempo real com pub/sub no Redis:
     - `thread_updated`: nova conversa criada ou timestamp/status alterado.
     - `message_created`: nova mensagem recebida (inbound) ou enviada (outbound/piloto).
   - O cliente web se conecta ao canal SSE do Workspace ativo, atualizando a listagem e o chat instantaneamente, com indicador sonoro/visual discreto de nova mensagem.
2. **Handoff Humano Bidirecional (Assumir e Devolver Atendimento)**:
   - Campo de controle de alçada na `Thread`: modo `human` vs `agent`.
   - Botão no cabeçalho do chat: **"Assumir Atendimento"**. Ao ser acionado:
     - O agente de IA é pausado naquela conversa específica (mensagens recebidas do contato são registradas na Thread mas não disparam o pipeline Celery do agente).
     - Um campo de envio de mensagem é habilitado no rodapé do chat para o operador digitar e despachar a resposta.
   - Endpoint `POST /api/v1/threads/{thread_id}/messages`: o backend despacha a mensagem humana diretamente para a API de egress do canal (WhatsApp Graph API, Telegram sendMessage, etc.), marcando a autoria como `operator`.
   - Botão **"Devolver ao Agente"**: reativa o agente de IA na conversa, com envio opcional de uma instrução de contexto para o agente.
3. **Player de Áudio e Visualizador de Imagens**:
   - Renderização rica de anexos em `media_urls`: reprodutor de áudio HTML5 com visualizador de ondas para áudios OGG/MP3 e modal lightbox para fotos e PDFs.

## User Stories

1. Como operador de atendimento, quero que novas mensagens recebidas de contatos no WhatsApp apareçam na tela do Inbox sem que eu precise recarregar a página, para que eu possa acompanhar atendimentos em tempo real.
2. Como operador, quero ver um indicador visual (badge de nova mensagem) e ouvir uma notificação sonora sutil quando um novo contato iniciar uma conversa, para não perder chamados urgentes.
3. Como operador, quero clicar em "Assumir Atendimento" em uma conversa crítica, para impedir imediatamente que o agente continue respondendo de forma automática.
4. Como operador que assumiu uma conversa, quero digitar uma resposta no campo de texto do chat e enviá-la, fazendo com que a mensagem chegue instantaneamente ao WhatsApp ou Telegram do cliente.
5. Como cliente externo no WhatsApp, quero receber a mensagem enviada pelo atendente humano na mesma conversa onde eu estava falando com o robô, de forma transparente.
6. Como operador, quero clicar em "Devolver ao Agente" após resolver a dúvida do cliente, para que o robô volte a atender automaticamente as próximas mensagens.
7. Como supervisor de atendimento, quero que a linha do tempo da conversa registre visualmente quando a conversa foi assumida por um humano, quando foi devolvida e quais mensagens foram enviadas pelo operador vs pelo agente.
8. Como operador, quero ouvir um áudio de voz enviado pelo cliente diretamente no balão da mensagem através de um player nativo, para não ter que baixar arquivos no meu computador.
9. Como operador, quero clicar em uma imagem anexada pelo cliente para visualizá-la expandida, para verificar comprovantes e fotos de produtos com facilidade.
10. Como sistema, quero que falhas na conexão SSE do operador realizem reconexão automática com backoff exponencial sem congelar a tela.

## Implementation Decisions

- **Mecanismo de Pub/Sub em Tempo Real**:
  - Redis Channels com chave: `workspace:{workspace_id}:threads`.
  - Sempre que o webhook processar uma mensagem (`channel_webhooks.py`) ou o worker Celery concluir um despacho de saída (`channel_pipeline.py`), um evento JSON leve é publicado no Redis (`channel_id`, `thread_id`, `message_id`, `direction`, `content_snippet`).
  - Endpoint FastAPI `GET /api/v1/threads/stream` utilizando `sse-starlette` com autenticação e isolamento por workspace.
- **Modelo de Handoff na Entidade `threads`**:
  - Novo campo na tabela `threads`: `assigned_to` (`agent` | `human`, padrão `agent`).
  - Quando `assigned_to == "human"`, o webhook de entrada persiste o turno em `thread_messages`, mas **não enfileira** a tarefa Celery de execução do agente.
  - Endpoint `POST /api/v1/threads/{thread_id}/assign`: recebe `{"assigned_to": "human" | "agent"}` e atualiza o estado da conversa, emitindo evento SSE.
- **Despacho de Mensagens do Operador**:
  - Endpoint `POST /api/v1/threads/{thread_id}/reply`: recebe texto e despacha diretamente para o conector de saída correspondente (`services.channel_egress`), gravando a mensagem com `direction="outbound"`, `role="operator"`.
- **Interface Web (`apps/web/src/app/threads/`)**:
  - Hook React `useThreadEvents(workspaceId)` consumindo o stream SSE via `EventSource`.
  - Formulário de resposta com textarea e botão de envio, ativo apenas quando a conversa estiver em modo `human`.
  - Componente de player de áudio para arquivos com extensão `.ogg`, `.mp3`, `.wav`.

## Testing Decisions

- **O que faz um bom teste**: Validar que a publicação de mensagens no canal aciona o evento SSE correto, que a transição de alçada bloqueia a execução do agente em novas mensagens e que o envio do operador dispara a chamada de egress.
- **Módulos Testados**:
  - Rota SSE de Threads: teste de integração conectando cliente HTTP e verificando recebimento de chunks de evento.
  - Bloqueio de Agente no Handoff: teste simulando mensagem de webhook com `assigned_to="human"`, certificando que nenhuma task Celery é agendada.
  - Despacho Manual do Operador: teste com mock do conector WhatsApp/Telegram verificando payload enviado para a API externa.
  - Componente Web do Inbox: teste de UI verificando alternância do botão "Assumir / Devolver" e habilitação do input de resposta.
- **Prior Art**:
  - Testes de streaming existentes em `apps/api/tests/unit/test_api_stream_routes.py` e testes de pipeline em `test_channel_pipeline.py`.

## Out of Scope

- Chat interno entre múltiplos operadores (whisper/chat interno de equipe).
- Distribuição automática de fila de chamados por atendente (*round-robin* de operadores humanos).

## Further Notes

Esta funcionalidade fecha a lacuna operacional mais requisitada em projetos de atendimento com IA: a garantia de que a equipe humana pode assumir o volante a qualquer momento sem trocar de plataforma.
