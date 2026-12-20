# 05: Ciclo Fechado RAG e Rastreabilidade de Casos Promovidos

**What to build:** Fechar o ciclo de autoaperfeiçoamento garantindo que documentos promovidos a partir de execuções históricas sejam indexados no pgvector e recuperados nativamente pela ferramenta `search_knowledge_base` em atendimentos futuros com dúvidas similares, mantendo a trilha de auditoria completa da run de origem.

**Blocked by:** 04: Promoção Curada de Execução para a Base de Conhecimento

**Status:** ready-for-agent

- [x] Rastreabilidade de origem: persistência e exibição do `source_run_id` no documento da Base de Conhecimento, com link direto no painel web para a execução que gerou aquele artigo.
- [x] A ferramenta `search_knowledge_base` no grafo de execução recupera chunks de documentos promovidos com cálculo semântico e score de relevância.
- [x] Exibição na timeline da execução quando um chunk citado se origina de um caso promovido por operador humano.
- [x] Suíte de testes de integração end-to-end do ciclo completo: execução original -> feedback/correção -> promoção -> ingestão vetorial -> nova execução com pergunta semanticamente semelhante recuperando o caso promovido e produzindo resposta aderente ao precedente.
