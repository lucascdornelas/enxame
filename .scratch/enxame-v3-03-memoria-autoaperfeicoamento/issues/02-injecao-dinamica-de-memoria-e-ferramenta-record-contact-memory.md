# 02: Injeção Dinâmica de Memória e Ferramenta do Agente `record_contact_memory`

**What to build:** Fazer com que o agente lembre de atendimentos anteriores injetando dinamicamente fatos conhecidos do contato no prompt do sistema antes de processar uma mensagem, e fornecer a ferramenta nativa `record_contact_memory` para que o agente registre autonomamente novas informações e preferências durante a conversa.

**Blocked by:** 01: Persistência e Gerenciamento de Memória de Contato (CRUD e Expurgo LGPD)

**Status:** closed

- [x] Resolução de contexto no runtime: se a execução estiver associada a um contato (`external_contact_id`), carregar as memórias ativas ordenadas por data de criação.
- [x] Injeção de contexto estruturado no prompt do sistema: bloco `[Contato Conhecido: <external_contact_id> | Fatos Relevantes: ...]`.
- [x] Ferramenta interna do agente `record_contact_memory(fact: str, category: str)` registrada no grafo do agente para execuções que possuem contato identificado, associando `source_run_id` e `workspace_id`.
- [x] Visualização na timeline da execução (`Timeline`) de registros de memórias consultadas e memórias salvas durante a execução.
- [x] Testes de integração simulando múltiplos turnos: um turno onde o agente grava um fato via `record_contact_memory` e um turno seguinte para o mesmo contato demonstrando a presença do fato no contexto injetado.
