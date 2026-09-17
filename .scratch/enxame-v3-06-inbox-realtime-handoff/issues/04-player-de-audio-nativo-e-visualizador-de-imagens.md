# 04: Player de Áudio Nativo e Visualizador de Imagens no Inbox

**What to build:** Suporte completo para reprodução e visualização de mídias enviadas ou recebidas nas conversas (`media_urls`). Mensagens contendo áudios de voz (comuns em WhatsApp e Telegram nos formatos OGG Opus, MP3 e WAV) passam a ser reproduzidas diretamente na linha do tempo por um player nativo com controles e progresso, e mensagens com fotos ou documentos gráficos contam com visualização expandida via modal lightbox.

**Blocked by:** 02: Transmissão em Tempo Real do Inbox via SSE

**Status:** ready-for-agent

- [ ] Suporte à renderização de URLs de mídia (`media_urls`) nos balões de mensagem do Inbox (`/threads`).
- [ ] Componente de player de áudio HTML5:
  - Detecção automática de formatos de áudio (`.ogg`, `.mp3`, `.wav`, `audio/*`).
  - Botão de play/pause, barra de progresso interativa, indicador de tempo decorrido e velocidade de reprodução (1x, 1.5x, 2x).
  - Estilização integrada ao design system do Enxame.
- [ ] Componente visualizador de imagem (Lightbox Modal):
  - Miniatura responsiva com loading state no balão de mensagem.
  - Ao clicar na imagem, abre modal expandido com visualização em alta resolução e opção de download/abrir em nova aba.
- [ ] Fallback elegante para outros tipos de anexos (PDFs, planilhas) exibindo ícone do arquivo, nome e botão de download.
- [ ] Testes de UI validando a renderização correta de balões com múltiplos anexos, acionamento do player de áudio e abertura do modal lightbox.
