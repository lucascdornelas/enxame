# 03 — Pesquisa Técnica: APIs de Mensageria (WhatsApp Cloud API e Telegram)

**Status:** Concluído  
**Data:** 13 de Setembro de 2026  
**Contexto:** Enxame Plataforma v3.0 — Hub Multi-Tenant de Agentes Operacionais  
**Autores/Fontes:** Documentação Oficial Meta for Developers (WhatsApp Business Cloud API v20.0/v21.0), Telegram Bot API Documentation & Core Specs.

---

## 1. Visão Geral e Objetivos

O Enxame v3.0 evolui de um executor local/homelab de automações para uma **plataforma multi-tenant** onde agentes de IA atuam diretamente em canais de mensageria conversacional. Para sustentar esse modelo, a camada de canais (`Channel`) precisa gerenciar a ingestão de eventos, handshake e segurança de webhooks, roteamento dinâmico entre workspaces, deduplicação de mensagens, ciclo de vida de tokens, limitações de taxa (*rate limits*), janelas de atendimento e transferência de mídias/áudios.

Este relatório investiga detalhadamente as duas principais integrações síncronas/assíncronas de mensageria instantânea:
1. **Meta WhatsApp Business Cloud API** (hospedada na nuvem da Meta).
2. **Telegram Bot API** (API oficial de bots do Telegram).

---

## 2. Meta WhatsApp Business Cloud API

A WhatsApp Cloud API permite que empresas integrem serviços ao WhatsApp sem a necessidade de hospedar e gerenciar servidores locais On-Premises. Todas as chamadas trafegam diretamente pelos servidores da Meta via Graph API (`https://graph.facebook.com/v20.0/`).

### 2.1. Handshake de Verificação do Webhook

Ao registrar uma URL de callback no Painel de Desenvolvedor da Meta (App Dashboard > WhatsApp > Configuration), a Meta emite uma requisição HTTP **`GET`** síncrona para validar a posse e a integridade do endpoint.

#### Parâmetros da Requisição `GET`:
* `hub.mode`: String, com valor fixo `subscribe`.
* `hub.verify_token`: String arbitrária configurada previamente pelo desenvolvedor na Meta.
* `hub.challenge`: Inteiro/String numérica gerada dinamicamente pela Meta.

#### Requisitos de Resposta:
* O servidor deve validar se `hub.mode === 'subscribe'` e se `hub.verify_token` corresponde ao token cadastrado.
* Em caso afirmativo, o servidor **deve retornar HTTP 200 contendo apenas o valor de `hub.challenge` no corpo da resposta (Content-Type: text/plain)**.
* Se a validação falhar, deve responder HTTP 403 Forbidden.

```
[Meta Graph Engine]
        |
        | GET /api/v1/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=XYZ&hub.challenge=1158201444
        v
 [Enxame Webhook Handler]
        |-- 1. Verifica se hub.mode == "subscribe"
        |-- 2. Valida se hub.verify_token == APP_VERIFY_TOKEN
        |-- 3. Retorna HTTP 200 com corpo: "1158201444"
        v
[Handshake Concluído]
```

### 2.2. Formato do Webhook de Mensagens Recebidas

Uma vez verificado, o webhook passa a receber eventos via **`POST`** com payloads JSON e cabeçalho de assinatura criptográfica.

#### Segurança e Autenticação de Entrada:
* **Cabeçalho:** `X-Hub-Signature-256: sha256=<HMAC-SHA256>`.
* **Cálculo:** HMAC calculado sobre o raw body da requisição usando o `APP_SECRET` da aplicação Meta.
* O Enxame **deve** calcular a assinatura sobre o payload bruto antes de qualquer parsing JSON e rejeitar com HTTP 401/403 qualquer requisição sem assinatura válida para mitigar ataques de spoofing.

#### Estrutura do Payload JSON (`messages`):
```json
{
  "object": "whatsapp_business_account",
  "entry": [
    {
      "id": "100654321987654", // WhatsApp Business Account ID (WABA ID)
      "changes": [
        {
          "value": {
            "messaging_product": "whatsapp",
            "metadata": {
              "display_phone_number": "5511999998888",
              "phone_number_id": "200987654321098" // Phone Number ID do remetente comercial
            },
            "contacts": [
              {
                "profile": {
                  "name": "Maria Silva"
                },
                "wa_id": "5511988887777" // Identificador WhatsApp do contato
              }
            ],
            "messages": [
              {
                "from": "5511988887777",
                "id": "wamid.HBgLNTV...", // Identificador único da mensagem (WAMID)
                "timestamp": "1725555555",
                "type": "text",
                "text": {
                  "body": "Gostaria de saber mais sobre o plano Pro."
                }
              }
            ]
          },
          "field": "messages"
        }
      ]
    }
  ]
}
```

#### Deduplicação de Mensagens (`wamid`):
* A Meta opera com política de entrega **at-least-once** (pelo menos uma vez). Em caso de latência superior a 5 segundos ou retorno HTTP diferente de 200, a Meta reenviará a mesma mensagem repetidamente com backoff exponencial.
* O campo `messages[].id` contém o **`wamid`** (`wamid.HBgL...`), uma chave única globalmente gerada pelo WhatsApp.
* **Mecanismo obrigatório no Enxame:**
  1. O endpoint receptor deve ler o `wamid`.
  2. Executar lookup de idempotência (via Redis com TTL de 24 horas: `SETNX idempotency:wa:{wamid} 1 EX 86400` ou constraint única em banco).
  3. Se já processado, retornar imediatamente HTTP 200 sem re-enfileirar para o agente.
  4. Responder HTTP 200 à Meta em menos de 2 segundos e delegar o processamento do fluxo agêntico a uma fila assíncrona (Redis Streams / Celery / Worker).

### 2.3. Autenticação e Ciclo de Vida de Tokens

A WhatsApp Cloud API exige um token Bearer para qualquer chamada à Graph API (`POST /v20.0/{phone_number_id}/messages`).

| Tipo de Token | Validade | Caso de Uso | Adequado para Produção? |
|---|---|---|---|
| **Temporary Access Token** | 24 horas | Testes manuais na interface do Graph API Explorer. | **Não**. Expira diariamente. |
| **User Access Token (Long-lived)** | ~60 dias | Gerado via fluxo OAuth de login de usuário do Facebook. | **Não**. Requer refresh periódico e depende da conta do usuário. |
| **System User Access Token (Permanent)** | **Permanente (Nunca expira)** | Criado no Meta Business Manager atrelado a um "System User". | **Sim (Padrão Ouro)**. Ideal para integrações de backend/SaaS. |

#### Configuração do System User Token:
1. No Meta Business Manager (`business.facebook.com`), navegar em **Configurações do Negócio > Usuários > Usuários do Sistema**.
2. Criar um Usuário do Sistema com perfil "Administrador" ou "Funcionário".
3. Atribuir o ativo correspondente: Conta do WhatsApp Business (WABA) com permissões completas de gerenciamento de mensagens (`whatsapp_business_messaging` e `whatsapp_business_management`).
4. Clicar em "Gerar novo token", selecionar o App da plataforma e definir validade como **"Nunca expira"**.

#### Modelos de Onboarding Multi-Tenant:
1. **Bring Your Own Credentials (BYOC):** O cliente insere no Enxame o `phone_number_id`, `waba_id` e o `System User Token` permanente gerado em seu próprio Meta Business Manager.
2. **Meta Embedded Signup (Recomendado para SaaS em escala):** O cliente clica em "Conectar WhatsApp" no painel do Enxame, abre o popup oficial da Meta (Facebook Login for Business com escopos do WhatsApp), autoriza o app do Enxame e o backend troca o `code` de autorização temporário por credenciais de acesso via Graph API.

### 2.4. Envio de Mensagens e Regras de Janela de Atendimento (24h)

#### Endpoint de Envio:
```http
POST https://graph.facebook.com/v20.0/{phone_number_id}/messages
Authorization: Bearer {system_user_token}
Content-Type: application/json
```

#### Exemplo de Envio de Mensagem Livre (Texto):
```json
{
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "5511988887777",
  "type": "text",
  "text": {
    "preview_url": false,
    "body": "Olá! Sou o agente virtual do Enxame. Como posso te ajudar?"
  }
}
```

#### A Janela de Atendimento de 24 Horas (*Customer Service Window*):
* **Gatilho:** Quando um usuário final envia uma mensagem para o número da empresa, uma janela de 24 horas é aberta (ou renovada).
* **Dentro da janela (0 a 24h):** O agente pode enviar mensagens livres (*free-form session messages*) de texto, áudio, imagens, botões interativos e listas sem necessidade de aprovação prévia de template.
* **Fora da janela (> 24h) ou Início de Contato Ativo:** O Enxame **não pode** enviar mensagens de texto livre. A tentativa resultará no erro **`131047: Re-engagement message`** (*Message failed to send because more than 24 hours have passed since the customer last replied*).
* **Solução fora da janela:** É obrigatório o envio de um **Message Template** aprovado previamente pela Meta (`type: "template"`):
```json
{
  "messaging_product": "whatsapp",
  "to": "5511988887777",
  "type": "template",
  "template": {
    "name": "reabertura_atendimento",
    "language": {
      "code": "pt_BR"
    },
    "components": [
      {
        "type": "body",
        "parameters": [
          { "type": "text", "text": "Maria" }
        ]
      }
    ]
  }
}
```
* Assim que o usuário responde ao template, uma nova janela de 24 horas se abre para o agente interagir livremente.

### 2.5. Suporte a Áudio e Mídia

#### Download de Mídias Recebidas (ex: Áudio do Usuário):
Quando o usuário envia uma nota de voz ou arquivo, o webhook não envia o binário diretamente, mas sim um identificador `media_id`:
```json
{
  "from": "5511988887777",
  "id": "wamid.HBgL...",
  "type": "audio",
  "audio": {
    "mime_type": "audio/ogg; codecs=opus",
    "sha256": "3a8b...",
    "id": "MEDIA_ID_123456",
    "voice": true
  }
}
```

**Fluxo de 2 etapas para obter o áudio no Enxame:**
1. **Obter a URL temporária de download:**
   ```http
   GET https://graph.facebook.com/v20.0/MEDIA_ID_123456
   Authorization: Bearer {system_user_token}
   ```
   Retorno:
   ```json
   {
     "url": "https://lookaside.fbsbx.com/whatsapp_business/attachments/...",
     "mime_type": "audio/ogg; codecs=opus",
     "sha256": "3a8b...",
     "file_size": 45020,
     "id": "MEDIA_ID_123456"
   }
   ```
2. **Baixar o arquivo binário:**
   Fazer requisição `GET` para a `url` retornada acima.  
   **Atenção Crítica:** A requisição ao CDN (`lookaside.fbsbx.com`) **deve** incluir o cabeçalho `Authorization: Bearer {system_user_token}` e `User-Agent`. O link expira em aproximadamente 5 minutos.
3. O Enxame armazena o binário em seu Object Storage (S3/MinIO), despacha para o motor de Speech-to-Text (Whisper/Groq/OpenAI) e injeta a transcrição no prompt do agente.

#### Envio de Áudio e Mídia pelo Agente:
Existem dois métodos para envio de mídia:
1. **Envio por Link Público (Recomendado para respostas geradas por TTS):**
   ```json
   {
     "messaging_product": "whatsapp",
     "to": "5511988887777",
     "type": "audio",
     "audio": {
       "link": "https://storage.enxame.ai/workspaces/ws_1/audio_res_42.ogg"
     }
   }
   ```
2. **Upload prévio para a Meta:**
   Fazer upload via `POST https://graph.facebook.com/v20.0/{phone_number_id}/media` (multipart/form-data com `messaging_product="whatsapp"` e o binário), obtendo um `id`, e enviando a mensagem com `{"audio": {"id": "UPLOADED_MEDIA_ID"}}`.

---

## 3. Telegram Bot API

A Telegram Bot API é uma interface HTTP simples e poderosa operada sobre `https://api.telegram.org/bot<token>/`.

### 3.1. Configuração de Webhook (`setWebhook`) e Segurança

Diferente da Meta, onde o webhook é cadastrado estaticamente na UI de desenvolvedor, no Telegram o registro é programático por bot.

#### Endpoint de Registro:
```http
POST https://api.telegram.org/bot<bot_token>/setWebhook
Content-Type: application/json

{
  "url": "https://api.enxame.ai/api/v1/webhooks/telegram/chan_123",
  "secret_token": "segredo_criptografico_de_1_a_256_caracteres",
  "max_connections": 40,
  "allowed_updates": ["message", "edited_message", "callback_query"],
  "drop_pending_updates": false
}
```

#### Segurança via `secret_token`:
* O parâmetro `secret_token` permite definir uma chave secreta (de 1 a 256 caracteres contendo `A-Z`, `a-z`, `0-9`, `_` e `-`).
* A cada webhook disparado, o Telegram envia o cabeçalho HTTP:
  ```http
  X-Telegram-Bot-Api-Secret-Token: segredo_criptografico_de_1_a_256_caracteres
  ```
* O Enxame valida esse cabeçalho contra o token armazenado no canal do workspace, garantindo que o webhook veio exclusivamente dos servidores do Telegram sem necessidade de inspecionar IP.

### 3.2. Formato de Payload de Updates

O payload recebido no webhook é um objeto `Update`:

```json
{
  "update_id": 89234105,
  "message": {
    "message_id": 1420,
    "from": {
      "id": 987654321,
      "is_bot": false,
      "first_name": "Lucas",
      "username": "lucas_dev",
      "language_code": "pt-br"
    },
    "chat": {
      "id": 987654321, // ID do chat (positivo = privado, negativo = grupo/canal)
      "first_name": "Lucas",
      "username": "lucas_dev",
      "type": "private"
    },
    "date": 1725555555,
    "text": "Qual o status do meu pedido?",
    "voice": {
      "file_id": "AwACAgQAAxkBAAICVG...",
      "file_unique_id": "AgADfQEA...",
      "duration": 4,
      "mime_type": "audio/ogg",
      "file_size": 24150
    }
  }
}
```

#### Identificadores e Deduplicação:
* `update_id`: Identificador incremental global por bot. Garante ordenação e deduplicação (`idempotency:tg:{bot_id}:{update_id}`).
* `chat.id`: Identificador único da conversa/destinatário. No Telegram privado, equivale ao `from.id`.
* `message.message_id`: Identificador sequencial da mensagem **dentro de um mesmo chat**. A chave única da mensagem no banco do Enxame deve ser composta: `(chat_id, message_id)`.

### 3.3. Limites de Taxa (*Rate Limits*)

A Bot API impõe limites rígidos que, se violados, resultam em HTTP **`429 Too Many Requests`**:

1. **Limite por Chat Individual:** Máximo de **1 mensagem por segundo** por chat (pequenos bursts permitidos, mas taxa sustentada acima de 1 msg/s resulta em 429).
2. **Limite Global por Bot:** Máximo de **30 mensagens por segundo** distribuídas entre todos os chats.
3. **Limite em Grupos/Canais:** Máximo de **20 mensagens por minuto** por grupo.

#### Tratamento Obrigatório no Enxame:
* **Fila de Saída com Throttling (Token/Leaky Bucket):** Antes de invocar a API de envio do Telegram, o despachante do Enxame deve respeitar o rate-limiter por `(bot_id, chat_id)` (1 req/s) e por `bot_id` (30 req/s).
* **Interceptação de 429:** A resposta do Telegram em caso de erro 429 inclui o campo:
  ```json
  {
    "ok": false,
    "error_code": 429,
    "description": "Too Many Requests: retry after 8",
    "parameters": {
      "retry_after": 8
    }
  }
  ```
  O despachante deve ler `parameters.retry_after`, pausar a fila para aquele destino durante o número de segundos informado e tentar novamente.

### 3.4. Download e Envio de Mídias/Áudio

#### Download de Mídia:
1. Ao receber uma mensagem com `voice`, `audio` ou `document`, capturar o `file_id`.
2. Obter o caminho do arquivo:
   ```http
   GET https://api.telegram.org/bot<token>/getFile?file_id=AwACAgQAAxkBAAICVG...
   ```
   Resposta:
   ```json
   {
     "ok": true,
     "result": {
       "file_id": "AwACAgQAAxkBAAICVG...",
       "file_unique_id": "AgADfQEA...",
       "file_size": 24150,
       "file_path": "voice/file_14.oga"
     }
   }
   ```
3. Baixar o binário diretamente via URL pública da Bot API:
   ```
   https://api.telegram.org/file/bot<token>/voice/file_14.oga
   ```
   *Limite de tamanho para download via Bot API:* 20 MB.

#### Envio de Mensagens e Mídias pelo Agente:
* **Texto:** `POST /sendMessage` com `chat_id`, `text`, `parse_mode: "MarkdownV2"` ou `"HTML"`.
* **Mensagem de Voz (Voice Note com Waveform):** `POST /sendVoice`
  * Suporta envio via URL pública (`voice: "https://..."`), `file_id` existente ou multipart upload.
  * Formato ideal: OGG codificado com OPUS (`audio/ogg; codecs=opus`), que ativa automaticamente o player em formato de onda na interface nativa do Telegram.
* **Documentos e Imagens:** `POST /sendPhoto`, `POST /sendDocument`.

---

## 4. Análise Comparativa Direta

| Dimensão | Meta WhatsApp Cloud API | Telegram Bot API |
|---|---|---|
| **Protocolo Base** | Graph API (`graph.facebook.com/v20.0/`) | Bot API (`api.telegram.org/bot<token>/`) |
| **Autenticação** | Token Bearer (System User Permanente) | Token no path da URL (`/bot<token>/`) |
| **Registro de Webhook** | App Dashboard ou API de gerenciamento WABA | Chamada programática `setWebhook` |
| **Handshake de Verificação** | `GET` com `hub.verify_token` + `hub.challenge` | Não há handshake GET; `secret_token` no header do POST |
| **Segurança de Payload** | `X-Hub-Signature-256` (HMAC com App Secret) | `X-Telegram-Bot-Api-Secret-Token` |
| **Janela de Conversa** | **24 horas** (apenas templates fora da janela) | **Sem janela** (envio a qualquer momento) |
| **Custo de Mensageria** | Tarifação por conversa (Meta pricing por categoria) | Gratuito (100% livre de custo por mensagem) |
| **Rate Limits** | 80 a 1000+ msgs/s (Tier do WABA: 1K a ilimitado) | 30 msgs/s global por bot; 1 msg/s por chat |
| **Deduplicação de Mensagem** | `messages[].id` (`wamid.xxx`) | `update_id` e `(chat.id, message_id)` |
| **Áudio de Voz (Voice Note)** | `audio/ogg; codecs=opus` com `"voice": true` | `sendVoice` (OGG OPUS) |
| **Download de Mídia** | 2 etapas (GET media_id -> GET url com Bearer Token) | 2 etapas (GET getFile -> GET /file/bot<token>/path) |

---

## 5. Implicações Arquiteturais para o Enxame Multi-Tenant

Para integrar esses canais mantendo o princípio de isolamento estrito de workspaces e alto desempenho de resposta, a arquitetura do Enxame deve adotar as seguintes diretrizes:

### 5.1. Isolamento de Credenciais por Workspace

Nenhuma credencial deve ser compartilhada entre workspaces ou gravada em texto plano.

#### Modelo de Dados da Entidade `channels`:
```sql
CREATE TABLE channels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    provider VARCHAR(30) NOT NULL, -- 'whatsapp_cloud' | 'telegram'
    status VARCHAR(20) NOT NULL DEFAULT 'active', -- 'active' | 'paused' | 'error'
    
    -- Identificadores públicos de roteamento rápido
    external_identifier VARCHAR(100) NOT NULL, -- WhatsApp: phone_number_id | Telegram: bot_id/username
    
    -- Credenciais sensíveis criptografadas (AES-256-GCM / Envelope Encryption)
    credentials_encrypted JSONB NOT NULL,
    
    -- Metadados operacionais e configurações de webhook
    webhook_secret VARCHAR(255) NOT NULL, -- WhatsApp: verify_token | Telegram: secret_token
    config JSONB DEFAULT '{}'::jsonb,
    
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    CONSTRAINT uq_provider_external_id UNIQUE(provider, external_identifier)
);

CREATE INDEX idx_channels_workspace ON channels(workspace_id);
```

#### Conteúdo do Payload Criptografado (`credentials_encrypted`):
* **WhatsApp Cloud API:**
  ```json
  {
    "waba_id": "100654321987654",
    "phone_number_id": "200987654321098",
    "system_user_token": "EAA...",
    "app_secret": "c5f9..." // Opcional se for multi-tenant centralizado
  }
  ```
* **Telegram:**
  ```json
  {
    "bot_token": "123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ",
    "bot_username": "meu_agente_bot"
  }
  ```

### 5.2. Estratégia de Roteamento Dinâmico de Webhooks

A arquitetura de webhook difere fundamentalmente entre Telegram e WhatsApp devido às restrições dos provedores:

```
                                  [ INTERNET ]
                                        |
       +--------------------------------+--------------------------------+
       |                                                                 |
       v (Telegram Updates)                                              v (WhatsApp Events)
POST /api/v1/webhooks/telegram/{channel_id}                      POST /api/v1/webhooks/whatsapp
       |                                                                 |
       |-- 1. Carrega Channel por ID                                     |-- 1. Extrai phone_number_id do JSON
       |-- 2. Valida X-Telegram-Bot-Api-Secret-Token                     |-- 2. Lookup Channel por phone_number_id
       |                                                                 |-- 3. Valida X-Hub-Signature-256
       +--------------------------------+--------------------------------+
                                        |
                                        v
                    [ Validador de Idempotência (Redis) ]
                           (wamid ou update_id)
                                        |
                               (Se novo evento)
                                        v
                    [ Retorna HTTP 200 Imediato (< 200ms) ]
                                        |
                                        v
                   [ Enfileirador de Mensagens (Async Queue) ]
                                        |
                                        v
                   [ Pipeline de Ingestão e Agente LangGraph ]
```

#### Roteamento do Telegram:
* **Estratégia:** Subcaminho parametrizado `/api/v1/webhooks/telegram/{channel_id}`.
* **Justificativa:** Como a chamada `setWebhook` aceita qualquer URL HTTPS arbitrária, cada canal cadastrado no Enxame possui sua própria rota dedicada. O Enxame faz o lookup direto por chave primária `channel_id`, obtém o `secret_token` e valida o cabeçalho em $O(1)$.

#### Roteamento do WhatsApp Cloud API:
* **Cenário A: Plataforma Centralizada SaaS (App Meta do Enxame):**
  * Na configuração da Meta, há uma única URL global: `https://api.enxame.ai/api/v1/webhooks/whatsapp`.
  * **Handshake GET:** O Enxame valida `hub.verify_token` contra o token master da aplicação.
  * **Mensagens POST:** O payload contém `entry[].changes[].value.metadata.phone_number_id`. O Enxame pesquisa no banco qual `Channel` possui `provider = 'whatsapp_cloud'` e `external_identifier = phone_number_id`. A partir do canal localizado, identifica o `workspace_id` e despacha para o agente correto.
* **Cenário B: Modelo BYO App (Cliente usa App Meta própria):**
  * O webhook pode ser configurado com subcaminho: `https://api.enxame.ai/api/v1/webhooks/whatsapp/{channel_id}`. O handshake `GET` valida o `webhook_secret` daquele canal específico.

### 5.3. Pipeline de Processamento Assíncrono e Buffer de Mensagens

Para garantir estabilidade, evitar timeouts impostos pelos provedores (WhatsApp e Telegram reenviam payloads se a resposta demorar > 5 segundos) e gerenciar limites de taxa:

1. **Camada de Ingestão Ultraleve (Webhook Receiver):**
   * Validação criptográfica do payload / cabeçalhos.
   * Checagem de idempotência no Redis (`SETNX`).
   * Despacho da mensagem bruta para fila (Redis Streams / RabbitMQ / SQS).
   * Resposta imediata `HTTP 200 OK` para o webhook.

2. **Camada de Pré-Processamento de Mídia:**
   * Se a mensagem contiver áudio, o worker faz o download seguro via API do canal.
   * Transcreve o áudio para texto (Speech-to-Text).
   * Converte anexos (PDFs, imagens) em texto/OCR ou payload multimodal.

3. **Camada de Conversação e LangGraph:**
   * Localiza ou cria a `Thread` correspondente ao contato (`(workspace_id, channel_id, external_user_id)`).
   * Executa o agente de IA com histórico conversacional e ferramentas.

4. **Despachante de Saída (*Outbound Dispatcher*):**
   * Controla fila de envio com **Rate Limiting Token Bucket**:
     * Para Telegram: Garante o intervalo de 1 msg/segundo por chat e limite global de 30 msgs/s.
     * Para WhatsApp: Monitora a janela de 24 horas; se expirada, aciona fallback para envio de template pré-aprovado ou gera alerta no painel de atendimento humano.
   * Executa retries exponenciais automáticos em caso de erro 429 ou 5xx temporário dos provedores.

---

## 6. Referências e Documentações Oficiais

1. **Meta for Developers — WhatsApp Business Cloud API:**
   * *Webhooks Reference & Payload Examples:*  
     `https://developers.facebook.com/docs/whatsapp/cloud-api/webhooks/payload-examples`
   * *Messages API (`/messages` endpoint):*  
     `https://developers.facebook.com/docs/whatsapp/cloud-api/reference/messages`
   * *Media API (Upload & Download Lifecycle):*  
     `https://developers.facebook.com/docs/whatsapp/cloud-api/reference/media`
   * *System Users and Permanent Access Tokens:*  
     `https://developers.facebook.com/docs/business-manager-apis/guides/system-users`
   * *Customer Service Window & Template Messaging Rules:*  
     `https://developers.facebook.com/docs/whatsapp/pricing`
2. **Telegram Bot API:**
   * *Telegram Bot API Official Reference:*  
     `https://core.telegram.org/bots/api`
   * *`setWebhook` specification and `secret_token`:*  
     `https://core.telegram.org/bots/api#setwebhook`
   * *Bot Rate Limits FAQ:*  
     `https://core.telegram.org/bots/faq#my-bot-is-hitting-limits-how-do-i-avoid-this`
   * *Voice & Audio Handling (`sendVoice` / `getFile`):*  
     `https://core.telegram.org/bots/api#sendvoice`
