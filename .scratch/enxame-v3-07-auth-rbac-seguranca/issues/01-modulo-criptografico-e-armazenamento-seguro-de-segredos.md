# 01: Módulo Criptográfico e Armazenamento Seguro de Segredos (AES-256-GCM)

**What to build:** Proteger credenciais e chaves confidenciais armazenadas no banco de dados através de criptografia de envelope em repouso. O sistema utiliza AES-256-GCM com chave mestra (`ENCRYPTION_MASTER_KEY`), garantindo que tokens de canais de mensageria (WhatsApp, Telegram) e segredos de ferramentas (senhas de bancos, tokens de APIs e servidores MCP) nunca sejam gravados em texto plano no PostgreSQL. Ao serem consultados pela API ou exibidos na interface web, os valores aparecem mascarados; durante a execução dos workers Celery, os dados são descriptografados apenas em memória efêmera.

**Blocked by:** None (can start immediately)

**Status:** completed

- [x] Módulo utilitário `enxame.security.crypto` fornecendo funções seguras de encriptação e decriptação utilizando AES-256-GCM com derivação de chave e nonce aleatório.
- [x] Suporte à variável de ambiente `ENCRYPTION_MASTER_KEY`, com geração automática de chave temporária de desenvolvimento com log de aviso caso não esteja configurada.
- [x] Coluna ou formato de armazenamento seguro de credenciais nas tabelas `channels` e `tools`, persistindo o payload cifrado em base64 junto ao nonce e tag de autenticação.
- [x] Mascaramento de dados sensíveis nas respostas da API REST (exibindo apenas sufixos ou `********`), impedindo o vazamento de chaves privadas em telas de listagem.
- [x] Descriptografia transparente apenas no momento do despacho de saída nos serviços de canais (`channel_egress.py`) e na inicialização de ferramentas (`tool_executor.py`).
- [x] Testes unitários do módulo de criptografia cobrindo cifragem, decifragem com chave correta, rejeição por integridade corrompida (tampering) e chave incorreta.
