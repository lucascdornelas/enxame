# Especificação: Camada de Canais, Conversas (Threads) e Ferramentas MCP

Status: ready-for-agent

## Problem Statement

Atualmente, o Enxame dispara agentes apenas através de gatilhos pontuais e efêmeros (`webhook`, `cron`, manual e encadeamento de agentes). Esse modelo não suporta aplicações reais de atendimento e interação contínua com usuários e sistemas:
1. Canais modernos de comunicação (WhatsApp, Telegram, Zendesk, Intercom) exigem continuidade de diálogo: uma mensagem recebida faz parte de uma conversa (`Thread`) com histórico prévio que deve ser contextualizado para o agente, e a resposta precisa ser enviada de volta ao canal correto respeitando limitações técnicas (janelas de 24h da Meta, assinaturas HMAC, formatos de mídia).
2. Para conectar sistemas externos (bancos de dados SQL, GitHub, Slack, sistemas legados), o usuário hoje precisa cadastrar ferramentas HTTP uma a uma manualmente, definindo schemas JSON complexos e parâmetros estáticos. Não há suporte ao ecossistema aberto de ferramentas prontas do Model Context Protocol (MCP), obrigando os operadores a reinventarem a roda para cada integração.

## Solution

Criar duas novas primitivas centrais de conectividade no Enxame:
1. **Canais e Conversas (`Channel` + `Thread`)**:
   - Uma entidade de primeira classe `Channel` no Workspace, configurando adaptadores para Meta WhatsApp Cloud API, Telegram Bot API, Zendesk Support e Intercom.
   - Um endpoint unificado de webhook para recebimento de mensagens externas com verificação de assinatura HMAC e handshake automático (GET/POST).
   - Gerenciamento persistente de `Thread` (a conversa aberta com o contato externo), garantindo deduplicação estrita de mensagens (por `wamid`, `update_id` ou ID de comentário), injeção do histórico recente no contexto do agente e despacho assíncrono da resposta gerada pelo agente de volta para a API do canal.
   - Suporte a modos de atuação: "Autônomo" (responde diretamente ao cliente final) e "Piloto Seguro" (posta rascunho ou nota interna no helpdesk).
2. **Integração com Servidores MCP (Model Context Protocol)**:
   - Um novo tipo de ferramenta `kind: mcp` configurável no Workspace.
   - O Enxame se conecta a servidores MCP remotos via transporte SSE/HTTP (ou contêiner isolado localmente), realiza o handshake de inicialização e descobre dinamicamente o catálogo de ferramentas (`tools/list`) e recursos expostos pelo servidor MCP.
   - Essas ferramentas descobertas são automaticamente disponibilizadas e validadas para os agentes vinculados ao Workspace, permitindo que agentes consultem bancos Postgres, manipulem arquivos ou consultem APIs através de servidores MCP existentes no mercado com zero código.

## User Stories

1. Como operador, quero cadastrar um Canal de WhatsApp Business informando o `Phone Number ID` e `Access Token`, para que meus agentes possam atender clientes no WhatsApp.
2. Como operador, quero cadastrar um Canal do Telegram informando o `Bot Token`, para que clientes interajam com o agente via Telegram.
3. Como operador, quero cadastrar um Canal do Zendesk configurando o webhook e credenciais de API, para que agentes façam triagem de chamados e respondam tickets.
4. Como operador, quero configurar se o agente no Zendesk ou Intercom responde publicamente ou insere apenas notas internas (rascunhos), para garantir uma operação segura durante a fase piloto.
5. Como usuário final no WhatsApp, quero enviar uma mensagem e receber a resposta do agente com continuidade de contexto, sem que ele esqueça o que falei na mensagem anterior.
6. Como sistema de mensageria externo que reenvia webhooks em caso de lentidão, quero que o Enxame deduplique mensagens duplicadas pelo ID único (`wamid`, `update_id`), para que o cliente não receba respostas repetidas nem gaste tokens duplicados.
7. Como operador, quero visualizar a lista de Conversas (`Threads`) ativas de um Canal com as últimas mensagens trocadas e o status da última execução.
8. Como operador, quero registrar a URL de um servidor MCP externo (via SSE) no meu Workspace, para que meus agentes acessem ferramentas padronizadas sem configuração manual de rotas HTTP.
9. Como operador, quero selecionar quais ferramentas descobertas no servidor MCP ficam ativas para determinado agente, mantendo o controle de superfície de ação do agente.
10. Como agente em execução, quero invocar uma ferramenta MCP recebendo os parâmetros validados pelo JSONSchema da ferramenta e obtendo a resposta estruturada para o raciocínio.
11. Como auditor de segurança, quero que as requisições de webhook rejeitem payloads com assinaturas HMAC inválidas, evitando injeções de mensagens forjadas.
12. Como operador, quero pausar ou desativar um Canal temporariamente, fazendo com que mensagens recebidas recebam uma resposta automática padrão de indisponibilidade ou sejam enfileiradas sem disparar agentes.

## Implementation Decisions

- **Modelo de Domínio para Canais e Mensageria**:
  - Nova entidade `channels`: `id` (UUID), `workspace_id`, `name`, `type` (`whatsapp`, `telegram`, `zendesk`, `intercom`), `credentials_encrypted` (JSON com tokens, secrets e chaves de webhook), `mode` (`autonomous`, `draft_internal_note`), `agent_id` (o agente padrão roteado), `status` (`active`, `paused`).
  - Nova entidade `threads`: `id` (UUID), `workspace_id`, `channel_id`, `external_contact_id` (telefone, chat_id ou ticket_id), `contact_metadata` (nome, e-mail), `last_message_at`, `status` (`open`, `closed`).
  - Nova entidade `thread_messages`: `id`, `thread_id`, `direction` (`inbound`, `outbound`), `external_message_id` (ex: `wamid`), `role` (`user`, `assistant`, `system`), `content` (texto), `media_urls` (lista de anexos), `run_id` (referência à execução que produziu a resposta), `created_at`.
- **Roteamento e Ingress de Webhooks**:
  - Rota dedicada de ingress: `/api/v1/channels/{channel_id}/webhook`.
  - Tratamento de handshake GET para verificação da Meta (`hub.challenge` e `hub.verify_token`).
  - Verificação de assinatura HMAC antes do processamento (rejeição com HTTP 401 caso inválida).
  - Tabela de deduplicação idempotente: inserção com restrição única em `(channel_id, external_message_id)`. Se já existir, a API retorna HTTP 200 imediatamente sem enfileirar execução.
  - A API grava a mensagem `inbound` na `Thread`, responde HTTP 200 para a plataforma externa (cumprindo os SLAs rígidos de 5 segundos) e enfileira a tarefa assíncrona Celery `process_channel_message`.
- **Execução do Grafo e Egress**:
  - O worker Celery recupera a conversa, monta o histórico dos últimos `N` turnos da `Thread` como mensagens de contexto para o agente LangGraph.
  - O agente executa normalmente com suas ferramentas e bases de conhecimento.
  - Ao concluir a execução com sucesso, o resultado em texto do agente é persistido como mensagem `outbound` na `Thread` e despachado para a API do canal de destino (POST na Meta Graph API, Telegram `sendMessage` ou Zendesk Tickets API).
- **Submódulo de Integração com Model Context Protocol (MCP)**:
  - Adição do tipo `kind: mcp` na entidade `tools` existente.
  - `config` da ferramenta armazena: `server_url`, `transport` (`sse`), `auth_header` e lista de `enabled_tools`.
  - Cliente MCP assíncrono implementado no backend: ao inicializar, consulta `tools/list` do servidor remoto e converte dinamicamente os schemas de ferramentas MCP no formato de ferramentas aceito pelo LangGraph (`BaseTool` ou função Pydantic).
  - Isolamento: conexões SSE com servidores MCP são estabelecidas apenas durante a sessão do worker Celery, com timeouts estritos e bloqueio de DNS rebinding reutilizando o `net_guard` do Enxame.

## Testing Decisions

- **O que faz um bom teste**: Avaliar o comportamento de ponta a ponta a partir de requisições HTTP simuladas de webhooks das plataformas externas, garantindo que o ciclo de vida da conversa ocorra corretamente e que as ferramentas MCP sejam invocadas através de seu protocolo padronizado.
- **Módulos Testados**:
  - Webhook Ingress: Handshake do WhatsApp, verificação de assinatura HMAC do Zendesk e Telegram `secret_token`.
  - Deduplicação: Envio simultâneo da mesma mensagem (mesmo `wamid`) verificando que apenas uma execução é criada.
  - Conversa Contínua: Envio sequencial de duas mensagens na mesma Thread verificando que o agente recebe o histórico do turno 1 no turno 2.
  - Adaptador MCP: Teste com mock de servidor MCP SSE, verificando a listagem dinâmica de ferramentas e a execução bem-sucedida de uma chamada de ferramenta `tools/call`.
- **Prior Art**:
  - Testes de webhooks existentes em `apps/api/tests/unit/test_api_hook_routes.py` e testes de ferramentas em `test_http_tool.py`.

## Out of Scope

- Conexão com números pessoais de WhatsApp via emulação não oficial (Baileys/Puppeteer) — apenas WhatsApp Cloud API oficial é suportado.
- Envio massivo de mensagens ativas de marketing (disparador em massa) — o foco da camada de canais é atendimento receptivo e conversacional.
- Servidores MCP baseados em stdio rodando na máquina host do operador sem conteinerização.

## Further Notes

O suporte nativo a MCP coloca o Enxame imediatamente em paridade com o ecossistema moderno de ferramentas de IA, permitindo aos usuários reutilizar centenas de conectores comunitários já existentes (Google Drive, Slack, GitHub, Postgres, Jira) sem esforço adicional de desenvolvimento.
