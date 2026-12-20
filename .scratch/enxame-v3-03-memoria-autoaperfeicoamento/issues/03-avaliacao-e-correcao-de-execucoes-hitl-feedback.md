# 03: Avaliação e Correção de Execuções por Operador Humano (HITL Feedback)

**What to build:** Permitir que operadores humanos avaliem execuções de agentes com avaliação positiva ou negativa, registrem correções do desfecho (resposta ideal) e incluam notas internas de auditoria, gerando métricas de assertividade e base para autoaperfeiçoamento.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [x] Tabela `run_feedbacks` com `id` (UUID), `workspace_id` (FK), `run_id` (FK runs, cascade), `rating` (`positive`, `negative`), `corrected_output` (Text nullable), `operator_notes` (Text nullable) e `created_at`.
- [x] Constraint garantindo feedback único por run (ou idempotente/atualizável por reavaliação).
- [x] Endpoints REST `POST /api/v1/runs/{run_id}/feedback` e `GET /api/v1/runs/{run_id}/feedback` com validação de tenant.
- [x] Interface na página de detalhes da Run (`/runs/[id]`): botões de polegar para cima / polegar para baixo, área expansível para inserir a resposta ideal corrigida e anotações do operador com feedback visual imediato.
- [x] Testes unitários e de integração cobrindo criação, leitura e atualização de feedback com isolamento por workspace.
