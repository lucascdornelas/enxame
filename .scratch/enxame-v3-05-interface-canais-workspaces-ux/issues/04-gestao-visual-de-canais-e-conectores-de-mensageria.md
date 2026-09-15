# 04: Gestão Visual de Canais e Conectores de Mensageria (/channels)

**What to build:** Implementar a tela `/channels` na aplicação web para listagem, cadastro, edição e controle de canais externos de comunicação (WhatsApp Cloud API, Telegram Bot API, Zendesk Support e Intercom com Modo Piloto), com visualização de endpoints de webhook e cópia de credenciais de integração em 1 clique.

**Blocked by:** 02: Sidebar de Navegação Moderna (AppSidebar) e Layout Responsivo

**Status:** ready-for-agent

- [ ] Nova rota e tela `/channels` integrada à Sidebar com listagem tabular dos canais cadastrados no workspace ativo (`GET /api/v1/channels`).
- [ ] Colunas informativas com identificação visual: nome, tipo do canal com ícone correspondente, modo operacional (badge para "Autônomo" vs. "Modo Piloto"), agente vinculado, status (Ativo/Pausado) e menu de ações.
- [ ] Diálogo assistido de cadastro/edição de canais com alternância dinâmica de formulário conforme o tipo de conector selecionado:
  - *WhatsApp*: `phone_number_id`, `access_token` e `verify_token`.
  - *Telegram*: `bot_token` e `webhook_secret`.
  - *Zendesk*: `subdomain`, `email`, `api_token` e chave alternadora de Modo Piloto.
  - *Intercom*: `access_token`, `client_secret` e chave alternadora de Modo Piloto.
- [ ] Seletor de agente associado (`agent_id`) populado dinamicamente com os agentes do workspace ativo.
- [ ] Card/gaveta com a URL de webhook dedicada (`/api/v1/channels/{id}/webhook`) e instruções para configuração na plataforma externa com botão "Copiar URL".
- [ ] Ações operacionais rápidas: alternador de pausa/ativação do canal e exclusão com diálogo de confirmação.
- [ ] Testes de componentes e integração cobrindo a renderização da listagem, submissão de canais válidos para cada conector e tratamento de erros de validação da API.
