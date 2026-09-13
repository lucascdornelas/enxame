# 02 — Arquitetura da Camada de Canais e Threads

Type: grilling
Status: unclaimed
Blocked by: 01

## Question

Como desenhar o ciclo de vida dos Canais (`Channel`) e Conversas (`Thread`) no Enxame? Especificamente: como unificar o recebimento de webhooks assíncronos (ex: WhatsApp Cloud API, Telegram, Zendesk), deduplicar mensagens repetidas, manter a sessão conversacional com histórico no LangGraph e despachar a resposta do agente de volta ao canal?
