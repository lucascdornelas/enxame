# 05: Simulador Web de Canais e Cliente de Teste de Agentes (/channels/simulator)

**What to build:** Uma tela dedicada de simulação (`/channels/simulator`) desenhada como um smartphone interativo (estilo WhatsApp/Telegram) para permitir que desenvolvedores e operadores testem os fluxos dos agentes, gravação de voz e a rotina de handoff sem depender de aparelhos físicos, chips ou aprovações da Meta. A tela se conecta via SSE para receber em tempo real tanto as respostas da IA quanto as intervenções humanas feitas pelo Inbox, com atalhos de acesso direto espalhados nas telas de Inbox, Canais e Agentes.

**Blocked by:** 01: Suporte a Canais Sandbox e Desvio de Egress, 02: Transmissão em Tempo Real do Inbox via SSE, 03: Handoff Humano Bidirecional

**Status:** ready-for-agent

- [ ] Nova rota e página `/channels/simulator` na interface web:
  - Layout visual de smartphone (moldura de celular com cabeçalho de contato, histórico de chat e barra de digitação).
  - Seletor de canal (filtrando canais cadastrados no workspace ou canal sandbox padrão) e campo para definir o número/identificador do contato de teste (ex: `+5511999999999`).
- [ ] Envio de mensagens simuladas pelo cliente:
  - Campo de texto com envio imediato que injeta a mensagem no webhook do canal correspondente.
  - Gravação de áudio de voz pelo navegador via microfone (`navigator.mediaDevices.getUserMedia` e `MediaRecorder`), gerando áudio WebM/WAV enviado como anexo de mídia simulado.
  - Botão de anexo para upload de imagem de teste.
- [ ] Recepção e exibição em tempo real na tela do smartphone mock:
  - Conexão SSE escutando a thread do contato de teste ativo.
  - Exibição de balões recebidos com distinção de quem respondeu: robô/agente de IA ou atendente humano que assumiu pelo Inbox.
- [ ] Atalhos contextuais de navegação:
  - Botão "Testar no Simulador" no cabeçalho do Inbox (`/threads`) abrindo o simulador com a conversa ativa pré-selecionada.
  - Botão de atalho rápido nas telas de gestão de Canais (`/channels`) e edição de Agentes (`/agents`).
- [ ] Documentação sucinta na própria página com orientações para testes locais via simulador web e para configuração opcional de canais reais de homologação (ex: bot gratuito do Telegram com túnel local `cloudflared`).
- [ ] Testes de ponta a ponta (E2E/UI) cobrindo a simulação completa: envio de mensagem de teste -> resposta da IA -> assumir no Inbox -> envio humano -> visualização da resposta humana no simulador.
