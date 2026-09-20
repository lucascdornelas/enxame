# 02: Motor de Raciocínio do Solution Architect com Introspecção e Geração de Blueprints

**What to build:** Implementar o motor inteligente do Solution Architect no backend. Fornece o endpoint de diálogo/chat (`POST /api/v1/architect/sessions/{session_id}/chat`) que recebe prompts do desenvolvedor, alimenta o modelo configurado via `ARCHITECT_PROVIDER` e `ARCHITECT_MODEL` com ferramentas de introspecção do Workspace (ferramentas cadastradas e templates oficiais) e gera/refina interativamente um rascunho de Blueprint YAML com prompts profundos, subagentes e schemas de ferramentas, validando a integridade estrutural em memória e persistindo os novos turnos na sessão.

**Blocked by:** 01: Entidade de Sessões de Arquitetura, CRUD e Persistência no Backend

**Status:** ready-for-agent

- [ ] Configuração de ambiente e Settings no backend:
  - `ARCHITECT_PROVIDER: str | None = None`
  - `ARCHITECT_MODEL: str | None = None`
  - Resolução automática com fallback para `DEFAULT_PROVIDER` e `DEFAULT_MODEL`.
- [ ] Ferramenta e módulo de introspecção do Solution Architect (`SolutionArchitectService`):
  - Injeta contexto do workspace: catálogo de ferramentas já existentes, canais suportados e templates oficiais disponíveis.
  - Prompt de sistema especializado que orienta a síntese de topologias completas (objetivos, prompts de sistema profundos com tom e regras de delegação, schemas de input e bases RAG recomendadas).
- [ ] Mecanismo de síntese e validação de Blueprint:
  - Extrai blocos YAML de blueprint da resposta do modelo e valida contra o schema e verificador de ciclos do Enxame.
  - Atualiza o `draft_yaml` da sessão persistida com o estado mais recente.
- [ ] Endpoint de diálogo:
  - `POST /api/v1/architect/sessions/{session_id}/chat`: recebe mensagem do usuário, processa o turno do arquiteto, retorna a resposta textual e o payload estruturado do Blueprint atualizado.
- [ ] Testes unitários do serviço e do endpoint de chat com mocks de LLM validando refinamento incremental e sanitização de YAML.
