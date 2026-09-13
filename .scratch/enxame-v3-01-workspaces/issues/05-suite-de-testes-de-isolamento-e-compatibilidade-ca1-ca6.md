# 05: Suíte de Testes de Isolamento e Compatibilidade CA1-CA6

**What to build:** Consolidar a suíte de testes de ponta a ponta com múltiplos tenants operando em concorrência real e certificar que todos os critérios de aceite fundamentais do Enxame (CA1 a CA6) permanecem verdes e totalmente retrocompatíveis com a execução local do `docker compose up`.

**Blocked by:** 04: Isolamento de Gatilhos, Execuções (Runs) e Contexto nos Workers Celery

**Status:** ready-for-agent

- [ ] Cenário de teste de integração concorrente: criação simultânea de recursos em `Workspace Alpha` e `Workspace Beta`, executando agentes em paralelo e checando ausência de cross-talk em banco, logs e métricas.
- [ ] Validação do Critério CA1: clone limpo com `.env` padrão e subida via `docker compose up` instancia o workspace `default` automaticamente sem passos manuais.
- [ ] Validação do Critério CA2: agente semeado no seed padrão é criado vinculado ao workspace `default` e dispara com sucesso no primeiro clique.
- [ ] Validação do Critério CA3: criação de ferramenta, agente e gatilho via API/interface web funciona de ponta a ponta no tenant ativo.
- [ ] Validação do Critério CA4: timeline de execução de passos em tempo real exibe os eventos corretamente no escopo do Workspace.
- [ ] Validação do Critério CA5: execução de `make test` passa com 100% de sucesso na suíte completa sem depender de chaves de provedor reais.
- [ ] Validação do Critério CA6: encadeamento de agentes funciona perfeitamente dentro do mesmo Workspace.
