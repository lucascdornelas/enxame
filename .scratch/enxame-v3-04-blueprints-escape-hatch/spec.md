# Especificação: Blueprints de Fluxos (Templates) e Escape Hatch para LangGraph

Status: ready-for-agent

## Problem Statement

Configurar uma operação de agentes do zero na interface web é um processo demorado e propenso a erros. Operadores e desenvolvedores precisam cadastrar repetidamente múltiplos agentes, redigir prompts extensos de sistema, configurar esquemas de ferramentas e ligar arestas de delegação e encadeamento manualmente, mesmo para padrões universais da indústria (como equipes de pré-vendas/SDR, triagem de atendimento/CS ou conciliação de backoffice).
Ao mesmo tempo, empresas e desenvolvedores seniores hesitam em adotar plataformas no-code/low-code proprietárias pelo receio de aprisionamento tecnológico (*vendor lock-in*): se a regra de negócio se tornar extremamente complexa ou exigir modelos de grafo que a interface não suporta, a empresa se vê sem saída e é obrigada a reescrever todo o trabalho do zero em código próprio.

## Solution

Resolver o início rápido e a saída sem atrito com duas capacidades fundamentais:
1. **Blueprints de Fluxos Declarativos (Templates)**:
   - Um formato de especificação formal em YAML/JSON (`Blueprint`) capaz de serializar uma topologia completa de agentes: agentes coordenadores e especialistas, prompts de sistema, ferramentas associadas (HTTP, Transform, MCP), bases de conhecimento, variáveis de ambiente e conexões de encadeamento e delegação.
   - Catálogo de templates oficiais pré-fabricados de alto impacto (Vendas/SDR com enriquecimento, CS L1/L2 com ações e handoff, Conciliação Fiscal/Bancária, SRE On-call Incident Responder, RH Onboarding).
   - Importação e exportação de Blueprints com validação estrita de integridade referencial em um clique via API e interface web.
2. **Escape Hatch: Compilador e Exportador para LangGraph**:
   - Um mecanismo de offboarding que pega qualquer Blueprint ou topologia ativa no Workspace e gera um pacote de projeto Python autônomo.
   - O código gerado utiliza a biblioteca oficial do `langgraph` e `langchain-core`, instanciando os grafos `StateGraph`, nós de inferência, chamadas de ferramentas e arestas condicionais de forma limpa, idiomática e legível.
   - O projeto exportado inclui `pyproject.toml` (ou `requirements.txt`), suíte de testes unitários básicos e instruções para execução independente em qualquer container ou máquina local, libertando a empresa da dependência da plataforma quando for necessário internalizar o agente "na mão".

## User Stories

1. Como novo operador da plataforma, quero selecionar um template pronto de "Agente SDR" ao criar meu Workspace, para começar com uma configuração funcional em minutos sem redigir prompts do zero.
2. Como operador, quero selecionar um template pronto de "Atendimento ao Cliente (CS)", para ter um fluxo de triagem e consulta a manuais de produto já configurado.
3. Como desenvolvedor, quero exportar a configuração dos meus agentes e ferramentas como um arquivo YAML (`blueprint.yaml`), para manter o versionamento da topologia no meu repositório Git.
4. Como integrador, quero importar um arquivo `blueprint.yaml` via API para provisionar automaticamente uma topologia completa em um novo Workspace de teste.
5. Como sistema de importação, quero validar o esquema do Blueprint rejeitando arquivos com dependências circulares não intencionais, ferramentas inexistentes ou variáveis obrigatórias não preenchidas.
6. Como arquiteto de software preocupado com aprisionamento tecnológico, quero clicar em "Exportar para LangGraph" no painel, para baixar o código-fonte Python equivalente à minha topologia visual.
7. Como desenvolvedor Python, quero inspecionar o código LangGraph gerado e constatar que ele é idiomático, legível e não depende de bibliotecas proprietárias ou servidores ocultos do Enxame.
8. Como desenvolvedor, quero rodar `uv run python main.py` no projeto exportado e verificar que o agente executa a mesma lógica conversacional que rodava na plataforma.
9. Como operador de segurança, quero que a exportação de Blueprints substitua segredos e tokens sensíveis por variáveis de ambiente padronizadas (placeholders `${API_KEY}`), evitando o vazamento acidental de chaves de produção.

## Implementation Decisions

- **Estrutura e Schema Formal do Blueprint (`blueprint.yaml`)**:
  - Schema Pydantic rigoroso com versionamento (`version: "3.0"`).
  - Seções:
    - `metadata`: `name`, `description`, `author`, `tags`, e campos opcionais de apresentação para o catálogo (`category`, `difficulty`, `estimated_setup_time`, `required_integrations`, `roi_highlight`).
    - `variables`: lista de parâmetros configuráveis exigidos na importação (ex: URLs de CRM, chaves de webhook).
    - `tools`: definições de ferramentas HTTP, Transform ou conexões de servidores MCP.
    - `knowledge_bases`: estruturas de bases de conhecimento necessárias para o fluxo.
    - `agents`: lista de agentes com `objective`, `system_prompt`, `model`, `tools` associadas, `delegates` e parâmetros de governança (max_iterations, teto de custo).
    - `triggers`: definições de gatilhos (cron, webhook ou canais) que disparam os agentes de entrada.
- **Mecanismo de Importação e Validação**:
  - Endpoint `POST /api/v1/workspaces/import-blueprint`.
  - Validador pré-importação: verifica a ausência de nós órfãos, resolve placeholders de variáveis fornecidos pelo usuário e cria todas as entidades dentro de uma única transação atômica do banco de dados no Workspace ativo.
- **Mecanismo de Exportação do Workspace**:
  - Endpoint `GET /api/v1/workspaces/export-blueprint`.
  - Serializa o estado atual das entidades do Workspace para o formato YAML, mascarando segredos (`credentials_encrypted`).
- **Compilador de Código para LangGraph (Offboarding)**:
  - Módulo `enxame.compiler.langgraph_exporter`:
    - Recebe a árvore do Blueprint validada e gera uma pasta contendo:
      - `graph.py`: Definição da classe `AgentState`, construção do `StateGraph()`, adição de nós (`model_node`, `tools_node`, nós de subagentes) e arestas condicionais de roteamento (`tools_condition`).
      - `tools.py`: Funções Python puras com decorador `@tool` correspondentes às ferramentas HTTP e Transform cadastradas no Blueprint.
      - `main.py`: Ponto de entrada CLI que inicializa o modelo via `langchain` e dispara a invocação do grafo.
      - `pyproject.toml`: Dependências limpas apenas com `langgraph>=0.2`, `langchain-core`, `httpx` e `pydantic`.
  - Endpoint `GET /api/v1/workspaces/export-code`: Retorna um arquivo ZIP para download com o projeto completo pronto para execução autônoma.

## Testing Decisions

- **O que faz um bom teste**: Validar a fidelidade bidirecional da serialização declarativa (importação/exportação atômica) e a corretude de compilação do código Python gerado sem depender de provedores de LLM externos.
- **Módulos Testados**:
  - Validador de Schema de Blueprint: Teste unitário com Blueprints válidos e inválidos (ex: schemas malformados, referências a ferramentas inexistentes).
  - Ingestão no Banco de Dados: Importar um blueprint de SDR e validar que as tabelas `agents`, `tools` e `triggers` foram povoadas corretamente com `workspace_id`.
  - Compilador LangGraph: Gerar o código Python de uma topologia de teste com delegação e executar um teste dinâmico importando o módulo gerado (`exec` ou `importlib`) para verificar se o grafo LangGraph compila e instancia a topologia sem exceções de sintaxe ou de grafo desconexo.
- **Prior Art**:
  - Suíte de construção de grafos existente em `apps/api/tests/unit/test_graph_builder.py` e testes de serialização em `test_api_schemas.py`.

## Out of Scope

- Marketplace público com cobrança de templates pagos de terceiros (o catálogo é estático/comunitário nesta fase).
- Importação reversa arbitrária (fazer upload de qualquer código Python arbitrário escrito à mão para virar nós visuais na interface web).

## Further Notes

O exportador de código funciona como a maior garantia de confiança para a adoção corporativa: saber que é possível "pegar o código e ir embora" a qualquer momento reduz a zero a fricção de entrada e permite que o Enxame seja adotado tanto para prototipagem ágil quanto para produção crítica.
