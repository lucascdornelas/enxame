# 03: Failover Automático e Resiliência de Provedores de LLM

**What to build:** Garantir a continuidade dos atendimentos dos agentes mesmo durante instabilidades temporárias dos provedores principais (erros HTTP 429 de sobrecarga, 500/503 de indisponibilidade ou timeouts na Anthropic, OpenAI ou Google). Permite configurar uma lista ordenada de modelos de contingência (fallback) no agente. O sistema tenta o modelo principal e, se houver falha de rede/provedor, chaveia automaticamente para o próximo modelo da lista, registrando na timeline da execução o failover para transparência e auditoria.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Campo `fallback_models: list[dict]` na entidade `agents` e no schema da API, armazenando a sequência ordenada de modelos reservas (ex: `[{"provider": "google", "model": "gemini-1.5-pro"}, {"provider": "anthropic", "model": "claude-3-5-sonnet"}]`).
- [ ] No adaptador de chat models (`enxame.adapters.chat_models`):
  - Função executora resiliente `invoke_with_fallback`: recebe o modelo principal e a cadeia de contingência.
  - Captura de exceções transitórias de conectividade e status HTTP (429, 500, 502, 503, 504, timeout).
  - Tentativa sequencial de cada modelo reserva respeitando os parâmetros do agente.
- [ ] Registro de auditoria na timeline da Execução (`Run`):
  - Gravação de metadados no `Step` informando `failover_triggered: true`, `original_model`, `fallback_model_used` e custo real do modelo secundário que gerou o output.
- [ ] Exibição na interface web da linha do tempo da Run (`/runs/{id}`): badge discreto de aviso "Failover Acionado" com indicação do modelo de contingência utilizado.
- [ ] Testes automatizados com mock de provedor simulando erro 503 no primeiro modelo e verificando a resposta bem-sucedida pelo segundo modelo com custo contabilizado corretamente.
