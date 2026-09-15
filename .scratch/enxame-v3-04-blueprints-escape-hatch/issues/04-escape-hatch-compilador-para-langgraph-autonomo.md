# 04: Escape Hatch — Compilador e Exportador para Projeto Autônomo em LangGraph (ZIP)

**What to build:** Permitir o offboarding total da plataforma através do download de um projeto Python autônomo, limpo e idiomático em LangGraph gerado a partir da topologia ativa do Workspace ou de um Blueprint, eliminando o risco de aprisionamento tecnológico (*vendor lock-in*).

**Blocked by:** 01: Schema Declarativo e Exportação de Blueprints do Workspace (YAML)

**Status:** ready-for-agent

- [ ] Compilador de código Python (`enxame.compiler.langgraph_exporter`) gerando:
  - `graph.py`: definição de `AgentState`, inicialização de `StateGraph()`, nós de inferência de LLM, nós de execução de ferramentas, nós de delegação/subgrafos para agentes especialistas e arestas condicionais de roteamento (`tools_condition`).
  - `tools.py`: funções Python com decorador `@tool` para as ferramentas HTTP e Transform da topologia, além de funções stub/retriever autônomas para ferramentas de busca em base de conhecimento (`search_knowledge_base`).
  - `main.py`: script de entrada com CLI interativa para invocar o grafo compilado diretamente no terminal e exemplo de invocação via webhook.
  - `pyproject.toml`: manifesto com dependências limpas e universais do ecossistema aberto (`langgraph>=0.2`, `langchain-core`, `httpx`, `pydantic`).
  - `README.md`: instruções de configuração de variáveis de ambiente (`.env.example`), execução com `uv run python main.py` e guia de extensão do grafo.
- [ ] Empacotamento em arquivo `.zip` e endpoint `GET /api/v1/workspaces/export-code` (com suporte a parâmetro opcional de blueprint).
- [ ] Botão de ação "Exportar Código (LangGraph)" na interface web permitindo download imediato do arquivo ZIP.
- [ ] Testes automatizados validando que o código Python gerado pelo compilador executa dinamicamente sem erros de sintaxe e compila o `StateGraph` do LangGraph de forma consistente com a topologia original.
