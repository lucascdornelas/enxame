# 03: Isolamento de Bases de Conhecimento e Particionamento no pgvector

**What to build:** Confinar as Bases de Conhecimento, documentos ingeridos e vetores de embedding (`pgvector`) estritamente ao Workspace proprietário. Ao realizar uma busca semântica (`search_knowledge_base`), a busca por similaridade vetorial deve obrigatoriamente filtrar apenas os chunks do Workspace do agente, prevenindo vazamentos de dados confidenciais entre empresas.

**Blocked by:** 01: Entidade Workspace e Resolução de Contexto de Tenant na API

**Status:** ready-for-agent

- [ ] Adição da coluna `workspace_id` nas tabelas `knowledge_bases`, `knowledge_documents` e `knowledge_chunks`.
- [ ] Criação de índice composto no PostgreSQL `(workspace_id, knowledge_base_id)` e índice vetorial particionado por tenant.
- [ ] Migration associando todas as bases, documentos e chunks existentes ao workspace `default`.
- [ ] Atualização do repositório de busca vetorial para injetar obrigatoriamente a cláusula `WHERE workspace_id = :workspace_id` antes da ordenação de cosseno/L2 do `pgvector`.
- [ ] As rotas de API `/api/v1/knowledge` passam a receber o `workspace_id` e isolar o upload e listagem de documentos.
- [ ] A ferramenta LangGraph `search_knowledge_base` recebe o `workspace_id` do agente em execução e não consegue recuperar chunks de outros tenants.
- [ ] Testes de integração ingerindo documentos com o mesmo conteúdo em workspaces diferentes e verificando que a busca vetorial retorna apenas os resultados do tenant autenticado.
