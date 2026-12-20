# Research 04 — Conectores de Helpdesk: Zendesk Support e Intercom

**Resolve:** `.scratch/enxame-plataforma-v3/issues/04-pesquisa-conectores-zendesk-e-intercom.md`  
**Data da pesquisa:** 2026-09-13  
**Fontes:** Documentação oficial do Zendesk Developer Portal (`developer.zendesk.com`), Zendesk Help Center (`support.zendesk.com`), e Intercom Developer Platform (`developers.intercom.com`). Todos os endpoints, estruturas de autenticação, schemas de assinatura HMAC e parâmetros foram extraídos da documentação de referência das plataformas (Zendesk API v2 e Intercom API v2.16).

---

## Sumário Executivo

A integração do Enxame com ecossistemas de helpdesk (Zendesk Support e Intercom) difere de canais de mensageria direta como WhatsApp e Telegram em três aspectos estruturais fundamentais:

1. **Dualidade de Visibilidade (Pública vs. Interna):** Toda interação suporta comentários dirigidos ao cliente final (públicos) ou notas internas visíveis apenas aos operadores humanos (privadas), habilitando o modo de operação **"Piloto Seguro" (Copiloto)** onde a LLM atua sugerindo rascunhos.
2. **Prevenção Rígida de Loops de Automação:** Tanto Zendesk quanto Intercom disparam webhooks em reações a alterações de tickets/conversas. Se o agente posta uma mensagem via API, a plataforma gera um evento de atualização. Sem salvaguardas explícitas de filtragem (tags, autoria de admin, tipo de evento), gera-se um loop infinito com consumo de LLM e estouro de rate limits.
3. **Prazos Estritos de Timeout em Webhooks:** O Zendesk possui timeout de 12 segundos e retry adaptativo; a Intercom impõe um limite agressivo de **5 segundos** para retorno HTTP 2xx antes de enfileirar falha e suspender o webhook por 15 minutos em caso de erros sucessivos. A ingestão no Enxame precisa ser puramente assíncrona (ACK imediato e processamento via fila).

---

## 1. Zendesk Support API

### 1.1 Webhooks e Triggers / Automations

O Zendesk oferece dois métodos de conexão para Webhooks na **Webhooks API** (`/api/v2/webhooks`):
1. **Event Subscriptions:** Subscrição direta a tipos fixos de eventos de objetos Zendesk (usuários, organizações).
2. **Conditional Ticket Events (Triggers e Automations):** Método padrão e recomendado pela Zendesk para atividade de tickets de suporte.

#### Configuração via Triggers
Um webhook criado com a subscrição `"conditional_ticket_events"` é associado a um ou mais **Triggers** (ou Automations) no Admin Center do Zendesk.
Na ação do Trigger, seleciona-se:
- Ação: **Notify active webhook** -> Escolhe-se o webhook configurado para o Enxame.
- **Request Body (JSON Payload):** O corpo da requisição pode ser customizado livremente utilizando placeholders Curlybars/Liquid do Zendesk.

Exemplo de payload JSON recomendado para o Enxame:
```json
{
  "event_type": "ticket.comment_created",
  "ticket_id": "{{ticket.id}}",
  "ticket_title": "{{ticket.title}}",
  "ticket_status": "{{ticket.status}}",
  "ticket_priority": "{{ticket.priority}}",
  "requester": {
    "id": "{{ticket.requester.id}}",
    "name": "{{ticket.requester.name}}",
    "email": "{{ticket.requester.email}}"
  },
  "current_user": {
    "id": "{{current_user.id}}",
    "name": "{{current_user.name}}",
    "email": "{{current_user.email}}"
  },
  "latest_comment": {
    "id": "{{ticket.latest_comment.id}}",
    "body": "{{ticket.latest_comment_rich}}",
    "is_public": {{ticket.latest_comment.is_public}},
    "author_id": "{{ticket.latest_comment.author.id}}"
  },
  "tags": [
    {% for tag in ticket.tags %}
      "{{tag}}"{% unless forloop.last %},{% endunless %}
    {% endfor %}
  ]
}
```

#### Autenticação e Verificação de Assinatura HMAC
As requisições de webhook enviadas pelo Zendesk incluem dois headers obrigatórios para validação de integridade:
- `X-Zendesk-Webhook-Signature`: Assinatura criptográfica calculada pela Zendesk codificada em Base64.
- `X-Zendesk-Webhook-Signature-Timestamp`: Timestamp UNIX (string) no momento do envio da requisição.
- `X-Zendesk-Account-Id`: ID numérico da conta Zendesk.

**Algoritmo de Validação:**
$$\text{CalculatedSignature} = \text{Base64}\Big(\text{HMAC-SHA256}\big(\text{SigningSecret},\, \text{Timestamp} + \text{RawBody}\big)\Big)$$

Onde:
- `SigningSecret`: Chave secreta de assinatura gerada no Admin Center ou via API (`GET /api/v2/webhooks/{webhook_id}/signing_secret`).
- `Timestamp`: O valor exato do header `X-Zendesk-Webhook-Signature-Timestamp`.
- `RawBody`: Os bytes brutos do corpo HTTP da requisição (antes de qualquer parsing JSON).
- *Segredo estático para testes preliminares de criação:* `dGhpc19zZWNyZXRfaXNfZm9yX3Rlc3Rpbmdfb25seQ==`.

A comparação entre a assinatura recebida e a calculada **deve ser executada em tempo constante** (`hmac.compare_digest` em Python) para prevenir ataques de timing.

#### Prazos de Timeout, Retries e Circuit Breaker
- **Timeout:** 12 segundos por requisição HTTP.
- **Retries:** Em respostas HTTP 409, 429 ou 503 (se `Retry-After` for menor que 60 segundos), e timeouts de conexão (até 5 tentativas).
- **Circuit Breaker:** É acionado se 70% das chamadas resultarem em erro dentro de uma janela de 5 minutos, ou se houver mais de 1.000 erros em 5 minutos (requer volume mínimo de 100 requisições). Quando disparado, pausa o webhook por 5 segundos antes de tentar reabrir.

---

### 1.2 Autenticação no Zendesk Support

Para que os agentes do Enxame façam chamadas à API do Zendesk, há duas modalidades suportadas:

| Critério | API Token (Basic Auth) | OAuth 2.0 (Bearer Token) |
|---|---|---|
| **Formato de Envio** | `Authorization: Basic base64(email/token:api_token)` | `Authorization: Bearer <access_token>` |
| **Escopo de Acesso** | Permissões globais do usuário/admin associado | Escopos granulares configurados (`tickets:read`, `tickets:write`, `read`, `write`) |
| **Ciclo de Vida** | Permanente até revogação manual no painel | Token com tempo de expiração e `refresh_token` |
| **Casos de Uso no Enxame** | Instalações on-premise/self-hosted com credencial direta do workspace | Modo Marketplace SaaS multi-tenant onde o cliente conecta com 1 clique |

---

### 1.3 Tickets API: Leitura de Histórico e Postagem

#### Leitura de Comentários Anteriores
Para recuperar a cadeia conversacional de um ticket:
- **Endpoint:** `GET /api/v2/tickets/{ticket_id}/comments.json`
- **Paginação:** Cursor-based (`page[size]=100`, `page[after]=...`).
- **Campos retornados:**
  - `id`: Identificador do comentário.
  - `type`: `"Comment"`.
  - `body` / `html_body`: Conteúdo da mensagem.
  - `public`: Booleano indicando visibilidade (`true` = visível para o cliente, `false` = nota interna privada).
  - `author_id`: ID do usuário que redigiu.
  - `attachments`: Lista de arquivos anexados (URLs, content_type, tamanho).

#### Postagem de Respostas e Notas
A criação de comentários e respostas é feita via atualização do ticket:
- **Endpoint:** `PUT /api/v2/tickets/{ticket_id}.json`
- **Content-Type:** `application/json`

**Exemplo 1: Modo Autônomo (Resposta Pública ao Cliente Final):**
```json
{
  "ticket": {
    "comment": {
      "body": "Olá! Verifiquei sua solicitação e confirmo que sua fatura foi atualizada com sucesso.",
      "public": true
    },
    "status": "pending"
  }
}
```

**Exemplo 2: Modo Piloto Seguro / HITL (Nota Interna Privada de Sugestão):**
```json
{
  "ticket": {
    "comment": {
      "body": "🤖 [Sugestão Enxame AI]\nIdentifiquei que o cliente deseja prorrogar a fatura #9812. De acordo com a base de conhecimento de Cobrança, clientes com mais de 12 meses podem ter prorrogação de até 5 dias.\n\nSugestão de resposta:\n'Olá! Prorrogamos o vencimento para 18/09 sem acréscimo de juros.'",
      "public": false
    },
    "tags": ["enxame_sugestao_pronta"]
  }
}
```

---

### 1.4 Rate Limits e Prevenção de Loops no Zendesk

#### Limites de Requisição (Tickets API)
O Zendesk limita requisições por conta por minuto com base no plano contratado:
- **Team:** 200 req/min
- **Growth:** 400 req/min
- **Professional:** 400 req/min
- **Enterprise:** 700 req/min (com opção de expansão High Volume API até 2.500 req/min).

Headers retornados pela API:
- `X-Rate-Limit`: Cota total permitida no minuto.
- `X-Rate-Limit-Remaining`: Requisições restantes na janela atual.
- `Retry-After`: Tempo em segundos para esperar quando o status `429 Too Many Requests` é retornado.

#### Prevenção Rígida de Loops Infinitos (Trigger Loops)
Quando o Enxame envia um `PUT /api/v2/tickets/{id}.json` adicionando um comentário, o Zendesk processa as regras de negócio novamente, o que acionaria o Trigger e reenviaria um webhook para o Enxame, provocando um loop infinito destrutivo.

**Salvaguardas Mandatórias no Zendesk Trigger:**
1. **Regra de Não-Loop por Tags:**
   - Condição de ativação do Trigger: `Tags > Contains none of the following > enxame_processed, enxame_bot_active`.
   - Ação do Enxame: Ao responder ou ao classificar, a chamada de API pode adicionar a tag `enxame_bot_replied`.
2. **Regra de Autoria do Comentário:**
   - Condição no Trigger: `Comment is > Present, and requester can see the comment` (apenas mensagens públicas).
   - E `Current user > Is not > [Usuário do Agente Enxame / Bot]`.
   - E `Update via > Is not > Web Service (API)` (opcional, restringe a eventos de interface web/e-mail de clientes).

---

## 2. Intercom API

### 2.1 Webhooks da Intercom

A plataforma de desenvolvedor da Intercom (`developers.intercom.com`) baseia-se em **Webhook Topics** configurados no Developer Hub.

#### Tópicos Críticos para Atendimento Agêntico:
- `conversation.user.created`: Disparado quando um cliente (User ou Lead) inicia uma nova conversa via Messenger ou e-mail.
- `conversation.user.replied`: Disparado quando o cliente envia uma nova réplica em conversa já existente.
- `conversation.admin.replied`: Disparado quando um operador humano responde à conversa.
- `conversation.admin.noted`: Disparado quando um operador cria uma nota interna.
- `conversation.operator.replied`: Disparado quando um bot interno (como Intercom Fin ou Custom Bot) responde.
- `conversation.admin.assigned`: Disparado quando a conversa é transferida de operador ou time.

#### Estrutura do Payload (Envelope de Notificação)
A Intercom entrega as notificações encapsuladas em um objeto com `type: "notification_event"`:
```json
{
  "type": "notification_event",
  "id": "notif_88c122d0-23ba-11e4-9464-79b01267cc2e",
  "topic": "conversation.user.replied",
  "app_id": "a86dr8yl",
  "created_at": 1734537561,
  "delivery_attempts": 1,
  "first_sent_at": 1734537561,
  "data": {
    "type": "notification_event_data",
    "item": {
      "type": "conversation",
      "id": "524",
      "open": true,
      "state": "open",
      "read": false,
      "priority": "none",
      "admin_assignee_id": 991267715,
      "team_assignee_id": null,
      "source": {
        "type": "conversation",
        "id": "403918349",
        "delivered_as": "customer_initiated",
        "body": "Como altero o cartão de crédito cadastrado na assinatura?"
      },
      "contacts": {
        "type": "contact.list",
        "contacts": [
          {
            "type": "contact",
            "id": "6762f1571bb69f9f2193bbbb",
            "name": "Maria Silva",
            "email": "maria@empresa.com"
          }
        ]
      }
    }
  }
}
```
*Atenção à versão v2.15+:* Os campos `body` e `subject` são entregues como texto puro (plain text) em vez de HTML bruto, e timestamps são entregues como inteiros UNIX.

#### Assinatura de Payload via Secret (HMAC-SHA1)
A autenticidade da requisição é garantida pelo header:
- `X-Hub-Signature`: Valor formatado como `sha1={hex_digest}`.

**Algoritmo de Validação:**
$$\text{CalculatedHex} = \text{HMAC-SHA1}\big(\text{client\_secret},\, \text{RawBody}\big).\text{hexdigest}()$$
$$\text{HeaderValue} == \text{"sha1="} + \text{CalculatedHex}$$

Onde:
- `client_secret`: Segredo do aplicativo gerado na página *Basic Information* do Developer Hub da Intercom.
- `RawBody`: Corpo bruto UTF-8 da requisição HTTP.

#### Requisito Crítico de Latência: Timeout de 5 Segundos
- **Timeout:** A Intercom exige que o servidor de webhook responda com status HTTP 2xx em **até 5 segundos**.
- **Comportamento de Falha:** Se a resposta exceder 5 segundos, a Intercom marca a tentativa como falha e realiza apenas **1 retry** após 1 minuto. Respostas de erro continuadas levam ao descarte temporário de notificações por uma janela de **15 minutos**.
- **Diretriz de Arquitetura:** O endpoint receptor do Enxame deve unicamente verificar a assinatura `X-Hub-Signature`, depositar o evento bruto em uma fila de mensagens (Redis/Cloud Tasks) e retornar imediatamente `200 OK` (latência típica < 25ms). A execução da LLM e chamadas de ferramentas rodam em worker desacoplado.

---

### 2.2 Autenticação na Intercom

Para atuar programaticamente:
1. **Workspace Access Token (Personal Access Token):**
   - Gerado diretamente no Developer Hub do workspace do cliente.
   - Ideal para automações próprias da empresa cliente. Não expira automaticamente.
2. **OAuth 2.0:**
   - Para integrações públicas multi-tenant.
   - Flow: Redirecionamento para `https://app.intercom.com/oauth`, captura do `code`, e troca em `POST https://api.intercom.io/auth/eagle/token`.
3. **Headers Obrigatórios em Todas as Requisições:**
   - `Authorization: Bearer <access_token>`
   - `Intercom-Version: 2.16` (ou versão da API travada pelo Enxame)
   - `Content-Type: application/json`

---

### 2.3 Conversations API: Ações e Handoff

A URL base padrão é `https://api.intercom.io` (para instâncias hospedadas na Europa, `https://api.eu.intercom.io`; na Austrália, `https://api.au.intercom.io`).

#### 1. Leitura Completa da Conversa
- **Endpoint:** `GET /conversations/{conversation_id}`
- Retorna o objeto `conversation` e a lista `conversation_parts` com até 500 mensagens/notas em ordem cronológica.

#### 2. Resposta Pública vs. Nota Interna Privada
Ambas são efetuadas pelo endpoint:
- **Endpoint:** `POST /conversations/{conversation_id}/reply`

**Modo Autônomo (Resposta Pública enviada ao cliente via Messenger):**
```json
{
  "message_type": "comment",
  "type": "admin",
  "admin_id": "991267715",
  "body": "Você pode alterar o cartão diretamente em Configurações > Cobrança > Forma de Pagamento."
}
```

**Modo Piloto Seguro (Nota Interna privada para operadores humanos):**
```json
{
  "message_type": "note",
  "type": "admin",
  "admin_id": "991267715",
  "body": "🤖 [Sugestão Enxame AI]: Cliente solicita alteração de cartão. O link direto do portal de autoatendimento é https://app.empresa.com/billing."
}
```

#### 3. Atribuição de Tags
Para organizar filas ou marcar contexto:
- **Endpoint:** `POST /conversations/{conversation_id}/tags`
```json
{
  "id": "7522907",
  "admin_id": "991267715"
}
```

#### 4. Reatribuição e Handoff Humano
Para transferir a conversa a um atendente ou time humano (sair do fluxo do agente):
- **Endpoint:** `POST /conversations/{conversation_id}/parts`
- **Payload para Atribuição a Admin/Team:**
```json
{
  "message_type": "assignment",
  "type": "admin",
  "admin_id": "991267715",
  "assignee_id": "8812345",
  "body": "Conversa transferida para a fila de Suporte N2 após solicitação de cancelamento pelo cliente."
}
```
*Nota:* Para atribuir a um time em vez de um operador individual, utiliza-se a estrutura equivalente com `team_assignee_id` ou especifica-se o ID do time em `assignee_id`.

---

### 2.4 Rate Limits e Prevenção de Loops na Intercom

#### Rate Limits
- **Cota Global:** 1.000 requisições por minuto por workspace.
- **Headers de Resposta:**
  - `X-RateLimit-Limit`: 1000
  - `X-RateLimit-Remaining`: Requisições restantes.
  - `X-RateLimit-Reset`: Timestamp UNIX em segundos indicando o momento do reset da janela de 1 minuto.
- Resposta ao exceder: HTTP `429 Too Many Requests`.

#### Prevenção de Loops
- **Filtragem de Tópicos:** O Enxame só deve acionar o loop agêntico para os tópicos `conversation.user.created` e `conversation.user.replied`.
- **Ignorar Ações de Admins:** Tópicos como `conversation.admin.replied` e `conversation.admin.noted` nunca disparam agentes de resposta externa.
- **Checagem de Autor:** No payload de `conversation.user.replied`, validar se o autor do último `conversation_part` pertence a um `contact` (tipo `user` ou `lead`), e nunca a um `admin` ou `bot`.

---

## 3. Implicações Arquiteturais para o Enxame (v3.0)

### 3.1 Modelagem de Canais e Threads

No modelo de dados do Enxame (`workspace_id` isolado):

1. **Entidade `channels`:**
   - `provider`: `"zendesk_support"` ou `"intercom"`.
   - `credentials` (criptografado em repouso):
     - Zendesk: `subdomain`, `email`, `api_token` (ou OAuth token), `webhook_signing_secret`.
     - Intercom: `access_token`, `client_secret` (para assinatura HMAC), `bot_admin_id`, `api_region` (`us`, `eu`, `au`).
   - `settings`:
     - `operating_mode`: `"copilot"` (Piloto Seguro) vs `"autonomous"` (Autônomo).
     - `human_handoff_team_id`: ID da equipe padrão para transferência em caso de dúvida ou escalação.

2. **Entidade `threads` (Conversas):**
   - No Zendesk: `external_thread_id` armazena o `ticket_id` (string numérica).
   - Na Intercom: `external_thread_id` armazena o `conversation_id`.
   - `contact_id`: Mapeado a partir do `requester.id` (Zendesk) ou `contacts[0].id` (Intercom).

### 3.2 Modos de Operação: "Piloto Seguro" vs "Autônomo"

```
                    [ Webhook Externo ]
                             │
                             ▼
                 [ FastAPI Webhook Gateway ]
                             │ (Valida HMAC + Salva Fila)
                             ▼
                 [ Worker Agêntico Enxame ]
                             │ (Executa Grafo / LLM / Tools)
                             ▼
                 [ Avaliação do Canal ]
                 ┌───────────┴───────────┐
                 │                       │
      (Modo: "copilot")         (Modo: "autonomous")
                 │                       │
                 ▼                       ▼
    [ Posta Nota Privada ]    [ Posta Resposta Pública ]
      Zendesk: public=false     Zendesk: public=true
      Intercom: type="note"     Intercom: type="comment"
                 │                       │
                 ▼                       ▼
      [ Operador revisa ]       [ Cliente recebe direto ]
```

- **Piloto Seguro (Copiloto / HITL):**
  - O agente tem acesso a ferramentas de consulta (bases de conhecimento vetoriais, status de pedidos, documentação técnica).
  - O resultado final nunca atinge o cliente final sem a revisão humana.
  - No Zendesk, grava uma nota amarela (`public: false`) contendo o resumo do raciocínio e a sugestão de texto. O analista de suporte clica em "Copiar para resposta pública", faz ajustes e envia.
  - Na Intercom, cria uma `note` com menção ao agente.
- **Autônomo (Full Agent):**
  - O agente responde diretamente como comentário público.
  - Conta com ferramenta de **Escalação Obrigatória (Handoff)**: Se a pontuação de confiança for insuficiente, ou se o usuário manifestar insatisfação, o fluxo agêntico não responde ao cliente e imediatamente executa o comando de reatribuição para uma fila humana (via Zendesk status `open` + tag `escalate_human`, ou Intercom `manageconversation` / `assignment`).

### 3.3 Ferramentas Nativas (Tools) a Registrar no Enxame

Para que os agentes operem via LangGraph e Tool-Calling:

| Nome da Ferramenta | Provedor | Função | Parâmetros |
|---|---|---|---|
| `zendesk_post_comment` | Zendesk | Adiciona comentário público ou nota interna | `ticket_id`, `body`, `is_public` (bool), `tags` (array) |
| `zendesk_update_ticket` | Zendesk | Modifica atributos e ciclo de vida | `ticket_id`, `status` (`pending`, `solved`, etc.), `priority` |
| `intercom_reply` | Intercom | Envia mensagem pública ou nota para admins | `conversation_id`, `body`, `is_note` (bool) |
| `intercom_assign` | Intercom | Transfere conversa para operador ou equipe | `conversation_id`, `assignee_id`, `team_id`, `note` |
| `intercom_tag` | Intercom | Adiciona tag à conversa para rastreamento | `conversation_id`, `tag_id` |

---

## 4. Matriz Comparativa Técnica

| Requisito | Zendesk Support | Intercom |
|---|---|---|
| **Mecanismo de Webhook** | Webhooks API acoplada a Triggers com Liquid | Subscrição por tópicos centralizados no App |
| **Header de Assinatura** | `X-Zendesk-Webhook-Signature` | `X-Hub-Signature` |
| **Algoritmo de Hash** | HMAC-SHA256 (Base64) | HMAC-SHA1 (Hexadecimal) |
| **Dados no Hash** | `Timestamp + RawBody` | `RawBody` |
| **SLA de Resposta HTTP** | 12 segundos | **5 segundos** (crítico) |
| **Postagem de Resposta Pública** | `PUT /tickets/{id}.json` (`comment.public: true`) | `POST /conversations/{id}/reply` (`message_type: "comment"`) |
| **Postagem de Nota Interna** | `PUT /tickets/{id}.json` (`comment.public: false`) | `POST /conversations/{id}/reply` (`message_type: "note"`) |
| **Handoff Humano** | Reatribuição de `assignee_id` / `group_id` | `POST /conversations/{id}/parts` (`message_type: "assignment"`) |
| **Rate Limit Típico** | 200 a 700 req/min por conta | 1.000 req/min por workspace |
| **Prevenção de Loops** | Condição em Trigger (`Update via != API`, tag guard) | Filtragem de tópicos (`conversation.user.*`) e checagem de autor |

---

## Conclusão e Próximos Passos

A modelagem de canais do Enxame v3.0 está plenamente capacitada a integrar Zendesk e Intercom de forma simétrica sob as abstrações de `Channel` e `Thread`. A principal recomendação arquitetural é garantir que o gateway de webhooks valide a assinatura criptográfica e descarregue o payload para fila assíncrona antes de processar qualquer nó agêntico, e que o modo padrão inicial para ambos os conectores seja sempre **"Piloto Seguro"** (`is_public: false` / `is_note: true`), garantindo segurança operacional até que o cliente ative explicitamente a autonomia total.
