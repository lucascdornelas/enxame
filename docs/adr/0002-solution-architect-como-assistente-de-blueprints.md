# ADR 0002: Solution Architect como Assistente Conversacional de Blueprints

## Status

Accepted

## Context

Projetar topologias multi-agentes completas no Enxame envolve coordenar múltiplos conceitos interligados:
agentes coordenadores e especialistas, delegações (`subagents`), ferramentas de integração (HTTP/transform/MCP),
gatilhos de automação (cron, webhooks, eventos de canal) e bases de conhecimento vetoriais com embeddings adequados.

Para usuários não técnicos ou equipes que buscam prototipagem rápida de novos fluxos de automação,
construir entidade por entidade de forma manual é moroso e propenso a inconsistências na malha de delegações.

O Enxame já conta com um mecanismo declarativo robusto de **Blueprints** (`BlueprintExport`, `import_blueprint`,
`TemplateSummary`), capaz de representar e validar uma arquitetura inteira de forma atômica e sanitizada contra ciclos.

## Decision

Criamos o **Solution Architect**, um assistente de arquitetura conversacional integrado à plataforma, estruturado sobre os seguintes pilares:

1. **Raciocínio via Endpoint Dedicado (`/api/v1/architect`) e Modelo Dedicado**:
   - As consultas e o raciocínio agêntico do arquiteto não rodam como `Runs` normais de clientes no banco, evitando misturar dados operacionais e de faturamento.
   - O modelo de IA utilizado pelo Solution Architect é governado por variáveis de ambiente dedicadas no servidor (`ARCHITECT_PROVIDER` e `ARCHITECT_MODEL`), mantendo essa configuração transparente e desacoplada do cliente final (sem expor seletores na UI). Caso não estejam configuradas, recorre ao `DEFAULT_PROVIDER` / `DEFAULT_MODEL`.
   - O arquiteto conta com ferramentas de introspecção do Workspace (catálogo de ferramentas pré-existentes, templates oficiais e validação de Blueprints em memória).
   - O streaming da resposta é transmitido em tempo real via SSE (`text/event-stream`), entregando o diálogo e o patch incremental do Blueprint estruturado.

2. **Persistência e Histórico de Sessões (`architect_sessions`)**:
   - Criação da tabela `architect_sessions` no PostgreSQL, isolada por `workspace_id`, armazenando `title`, histórico de mensagens, metadados da proposta e o rascunho vivo de Blueprint (`draft_yaml`).
   - A interface em `/architect` inclui uma barra lateral retrátil (drawer / histórico) listando sessões anteriores, permitindo criar novos projetos, reabrir sessões antigas ou excluir rascunhos descartados.
   - Permite que desenvolvedores pausem e retomem o processo de design a qualquer momento, mantendo versionamento dos rascunhos sugeridos.

3. **Interface Dividida (Split View em `/architect`)**:
   - Painel esquerdo: diálogo guiado em linguagem natural, com sugestões de partida rápida (quick inspiration prompts) e suporte a importar templates oficiais existentes para personalização assistida por IA.
   - Painel direito: renderizador dinâmico da topologia em tempo real baseado no grafo de nós (`TopologyGraph`), permitindo visualizar os agentes, dependências, canais e bases sugeridas antes de qualquer mutação no ambiente real.
   - Navegação: entrada primária no grupo **Soluções** da Sidebar (`/architect`, com `SparklesIcon`), além de atalhos contextuais ("Projetar com IA" em `/topology` e "Personalizar com IA" em `/templates`).

4. **Síntese de Prompts e RAG Completo**:
   - O Solution Architect entrega a especificação pronta para produção: prompts de sistema detalhados para cada agente, regras de tom, diretrizes de delegação, schemas de ferramentas e sugestões nominais de bases de conhecimento.
   - A cada turno de resposta, emite texto conversacional explicativo acompanhado do payload estruturado do Blueprint YAML atualizado.

5. **Provisionamento Seguro e Flexível**:
   - O usuário revisa o rascunho proposto e decide se deseja aplicar os recursos incrementalmente no workspace atual ou instanciar um novo Workspace dedicado para a solução.
   - Variáveis e credenciais sensíveis identificadas pela IA são declaradas como parâmetros obrigatórios do Blueprint, solicitadas ao usuário em modal seguro de importação.

6. **Restrição de Alçada por RBAC**:
   - O acesso ao Solution Architect é restrito aos papéis `builder` e `admin` (`RequireBuilderDep`), preservando o isolamento de operadores de atendimento e visualizadores.

## Consequences

- **Positivas**:
  - Elimina a barreira de entrada para criação de fluxos agênticos complexos.
  - Reutiliza 100% da infraestrutura declarativa e testes de `Blueprints`.
  - Garante segurança: nenhuma ferramenta ou agente é gravado em produção sem confirmação e inspeção visual prévia do desenvolvedor.
- **Trade-offs**:
  - Exige modelo LLM com boa capacidade de raciocínio estruturado (ex: Gemini 2.5/Claude Sonnet/GPT-4o) para sintetizar schemas YAML válidos.
  - Adiciona uma tabela de sessões (`architect_sessions`) e componentes dedicados de UI.
