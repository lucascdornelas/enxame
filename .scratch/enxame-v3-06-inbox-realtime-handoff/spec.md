# Especificação: Inbox em Tempo Real (SSE) e Intervenção Humana (Handoff)

Status: ready-for-agent

## Problem Statement

Atualmente, o Inbox operacional de conversas (`/threads`) opera sob um modelo estático de requisições HTTP:
1. **Ausência de Tempo Real**: Quando um contato externo envia uma nova mensagem via WhatsApp, Telegram, Zendesk ou Intercom, o operador na interface web não é notificado e não visualiza o novo turno sem recarregar manualmente a tela (F5) ou trocar de conversa.
2. **Impossibilidade de Intervenção Humana (Handoff Operacional)**: Os agentes respondem de forma 100% autônoma ou postam apenas rascunhos internos. Se um atendimento desandar, se o cliente solicitar um atendente humano ("falar com atendente") ou se o operador perceber uma resposta inadequada, não há como assumir o controle da conversa pela interface web, enviar uma mensagem diretamente ao canal externo e pausar o agente temporariamente.
3. **Falta de Suporte a Mídia**: Mensagens contendo áudios de voz (comuns em WhatsApp/Telegram) e fotos são exibidas apenas como texto cru ou links estáticos, sem reprodutor de áudio integrado ou pré-visualização de imagem.
4. **Ausência de Cliente de Teste para Agentes e Canais**: Não há uma forma rápida e isolada para desenvolvedores e operadores testarem os fluxos de conversação dos agentes e a intervenção humana sem depender de chips de celular físicos, contas empresariais na Meta ou deploys em produção. Para reproduzir o ambiente de um mensageiro (como o WhatsApp), é necessário simular tanto o envio de mensagens pelo cliente final (incluindo áudios de microfone e imagens) quanto a recepção das respostas do agente e do operador em tempo real.

## Solution

Profissionalizar o Inbox operacional (`/threads`) transformando-o em um canal de atendimento ao vivo com quatro capacidades essenciais:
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
4. **Cliente de Teste dos Agentes (Simulador de Canal Web & Sandbox)**:
   - Interface dedicada de simulação (`/channels/simulator`) estilizada como mockup de smartphone (estilo WhatsApp/Telegram).
   - Atalhos de acesso direto ("Testar no Simulador") integrados na barra superior do Inbox (`/threads`), na tela de edição de Agentes (`/agents`) e na gestão de Canais (`/channels`).
   - Suporte a canais em modo Sandbox (`is_sandbox: true`): no egress de mensagens (`channel_egress.py`), canais sandbox não realizam chamadas HTTP externas para APIs de terceiros; a saída é publicada diretamente no Redis/SSE da conversa simulada.
   - Recursos completos do cliente de teste:
     - Envio de texto e seleção de número/identificador simulado do cliente (ex: `+5511999999999`).
     - Gravação de áudio de voz pelo navegador via microfone (`MediaRecorder` API) e upload de arquivos de imagem, permitindo testar de ponta a ponta a transcrição, resposta da IA e o player de áudio do Inbox.
     - Conexão SSE em tempo real na tela do smartphone mock, exibindo as respostas automáticas da IA e as mensagens manuais enviadas pelo operador humano no Inbox.
   - Suporte e documentação operacional para canais reais de homologação (ex: criação de bot de testes gratuito no Telegram via `@BotFather` conectado ao Enxame local via túnel `cloudflared tunnel` ou uso do número de teste da Meta Cloud API).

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
11. Como desenvolvedor ou operador, quero acessar a tela do Simulador Web (`/channels/simulator`) a partir de links diretos no Inbox ou na edição de Agentes/Canais, para testar fluxos conversacionais sem precisar de um chip real de WhatsApp ou aprovações da Meta.
12. Como testador no Simulador Web, quero digitar mensagens e gravar áudios de voz pelo microfone simulando um cliente externo, verificando se a IA responde de forma coerente e se o operador humano consegue ouvir e intervir pelo Inbox.
13. Como testador no Simulador Web, quero ver imediatamente na tela do smartphone mock as mensagens digitadas pelo operador humano no Inbox quando ele assume o atendimento.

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
- **Canais Sandbox e Desvio de Egress**:
  - Novo campo booleano na entidade `channels`: `is_sandbox` (default: `false`).
  - No conector `services.channel_egress`: se `channel.is_sandbox == True`, as chamadas de rede HTTP externas (para Meta Graph API, Telegram sendMessage, etc.) são ignoradas/ignoradas em mock; a mensagem é salva no banco e publicada diretamente no tópico SSE da thread, permitindo que a tela do simulador receba o turno instantaneamente sem falhar por falta de credenciais reais.
- **Interface Web do Simulador (`apps/web/src/app/channels/simulator/`)**:
  - Componente de smartphone mock interativo que seleciona o canal/agente de teste e número de telefone simulado.
  - Botão de gravação de áudio utilizando `navigator.mediaDevices.getUserMedia` e `MediaRecorder`, enviando o áudio gravado em base64 ou multipart para criação da mensagem de entrada com anexo de mídia.
  - Escuta SSE dedicada para a conversa ativa do simulador, exibindo balões de cliente (inbound), agente (outbound bot) e operador humano (outbound human) em tempo real.
  - Botões de atalho "Testar no Simulador" incorporados no cabeçalho do Inbox (`/threads`), na tela de edição de Agentes e na lista de Canais.
- **Interface Web do Inbox (`apps/web/src/app/threads/`)**:
  - Hook React `useThreadEvents(workspaceId)` consumindo o stream SSE via `EventSource`.
  - Formulário de resposta com textarea e botão de envio, ativo apenas quando a conversa estiver em modo `human`.
  - Componente de player de áudio para arquivos com extensão `.ogg`, `.mp3`, `.wav`.

## Testing Decisions

- **O que faz um bom teste**: Validar que a publicação de mensagens no canal aciona o evento SSE correto, que a transição de alçada bloqueia a execução do agente em novas mensagens, que o envio do operador dispara a chamada de egress apropriada e que canais sandbox recebem e despacham mensagens de teste sem conexões de rede externas.
- **Módulos Testados**:
  - Rota SSE de Threads: teste de integração conectando cliente HTTP e verificando recebimento de chunks de evento.
  - Bloqueio de Agente no Handoff: teste simulando mensagem de webhook com `assigned_to="human"`, certificando que nenhuma task Celery é agendada.
  - Despacho Manual do Operador: teste com mock do conector WhatsApp/Telegram verificando payload enviado para a API externa.
  - Canal Sandbox e Egress Bypass: teste verificando que canais com `is_sandbox=True` não disparam chamadas HTTP externas e publicam o evento no barramento Redis/SSE.
  - Componente Web do Inbox e Simulador: teste de UI verificando alternância do botão "Assumir / Devolver", habilitação do input de resposta e rendering do smartphone mock com gravação de áudio.
- **Prior Art**:
  - Testes de streaming existentes em `apps/api/tests/unit/test_api_stream_routes.py` e testes de pipeline em `test_channel_pipeline.py`.

## Out of Scope

- Chat interno entre múltiplos operadores (whisper/chat interno de equipe).
- Distribuição automática de fila de chamados por atendente (*round-robin* de operadores humanos).

## Further Notes

Esta funcionalidade fecha a lacuna operacional mais requisitada em projetos de atendimento com IA: a garantia de que a equipe humana pode assumir o volante a qualquer momento sem trocar de plataforma.
