# 04: Promoção Curada de Execução para a Base de Conhecimento

**What to build:** Permitir que um operador promova uma execução bem-sucedida ou corrigida diretamente para a Base de Conhecimento do Workspace com um clique, transformando o caso real (pergunta + desfecho auditado) em um documento canônico vetorizado via Celery e pgvector.

**Blocked by:** 03: Avaliação e Correção de Execuções por Operador Humano (HITL Feedback)

**Status:** ready-for-agent

- [x] Campo/status de rastreamento de promoção no modelo da execução (`promoted_to_knowledge_at` ou status `promoted` em `RunRow`).
- [x] Endpoint `POST /api/v1/runs/{run_id}/promote-to-knowledge` recebendo `knowledge_base_id`, `title` (opcional) e `content` (editável).
- [x] O endpoint persiste um novo `DocumentRow` na base de conhecimento selecionada vinculando metadados de origem (`source_run_id`) e dispara a tarefa Celery existente `ingest_document`.
- [x] Interface no painel da Run (`/runs/[id]`): botão de ação "Promover para Base de Conhecimento" abrindo modal com seleção de base, sugestão pré-preenchida do caso (pergunta original e resposta final/corrigida) para edição pelo operador, e badge indicando quando uma run já foi promovida.
- [x] Testes de integração validando criação do documento, atualização do status da run e enfileiramento da tarefa assíncrona de ingestão.
