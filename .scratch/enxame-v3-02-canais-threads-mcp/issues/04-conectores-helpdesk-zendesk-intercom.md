# 04: Conectores de Helpdesk: Zendesk e Intercom (Modo Piloto e Autônomo)

**What to build:** Permitir a atuação de agentes em sistemas de Helpdesk (Zendesk Support e Intercom), suportando tanto respostas públicas para o cliente final quanto rascunhos em notas internas privadas para validação do operador humano (modo piloto seguro).

**Blocked by:** 02: Ingress de Webhook, Deduplicação Idempotente e Gestão de Threads

**Status:** ready-for-agent

- [ ] Adaptador de egress para Zendesk Support API (`POST /api/v2/tickets/{id}/comments.json`):
  - Suporte ao modo `draft_internal_note` (`public: false`) para postagem de rascunhos de resposta auditáveis.
  - Suporte ao modo `autonomous` (`public: true`) para atendimento direto.
  - Marcação de tags no ticket para impedir loops de auto-resposta em webhooks disparados pelo próprio agente.
- [ ] Adaptador de egress para Intercom API v2.16 (`POST /conversations/{id}/reply`):
  - Alternância entre `message_type: "note"` (nota interna) e `message_type: "comment"` (resposta pública).
- [ ] Integração dos adaptadores à task `process_channel_message`.
- [ ] Testes de integração simulando tickets abertos no Zendesk e Intercom, verificando a criação de notas internas no modo piloto e respostas públicas no modo autônomo.
