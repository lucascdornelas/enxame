# Especificação: Solution Architect — Assistente Conversacional de Modelagem e Provisionamento de Blueprints

Status: ready-for-agent

## Problem Statement

Atualmente, projetar e implementar estruturas operacionais completas de inteligência artificial no Enxame exige que o desenvolvedor crie manualmente cada entidade isolada:
1. **Fricção de Modelagem Manual**: Para construir um fluxo de atendimento corporativo ou automação de backoffice, o usuário precisa cadastrar ferramentas HTTP/Transform uma a uma, configurar schemas JSON rigorosos, redigir prompts de sistema profundos, conectar bases de conhecimento RAG, orquestrar delegações de subagentes e amarrar gatilhos ou canais externos.
2. **Erros de Configuração e Inconsistência de Malha**: Configurar múltiplos agentes colaborativos sem uma visão integrada frequentemente gera problemas sutis de alçada, falhas de delegação (ex: nomes de aliases incorretos) ou prompts rasos que não orientam adequadamente quando acionar ferramentas.
3. **Falta de Acessibilidade para Ideação de Alto Nível**: Usuários de negócio, gestores ou desenvolvedores que conhecem os requisitos de um problema operacional querem apenas descrever o fluxo em linguagem natural (ex: *"preciso de uma equipe com triagem N1, suporte N2 especializado em pagamentos, consulta de pedidos e escalonamento humano"*) e ter a arquitetura inteira planejada e proposta com boas práticas consolidadas.

## Solution

Criar o **Solution Architect**, um assistente conversacional inteligente de alto nível integrado ao Enxame que concebe, planeja, gera e refina topologias multi-agentes completas sob medida para a necessidade do usuário.

O Solution Architect atua como um parceiro de arquitetura agêntica:
- **Diálogo Guiado e Introspecção**: O usuário descreve seu objetivo operacional e o assistente formula perguntas esclarecedoras, pesquisa ferramentas pré-existentes no Workspace e templates oficiais, sugerindo a melhor estrutura multi-agentes.
- **Rascunho Vivo de Blueprint com Preview em Grafo (Split View)**: À medida que a conversa avança, o assistente emite explicações e gera/atualiza incrementalmente um `Blueprint` declarativo completo. A interface (`/architect`) exibe lado a lado o chat e o grafo visual interativo dos nós e dependências em tempo real.
- **Engenharia de Prompt e Definição Completa**: O assistente gera prompts de sistema completos, objetivos, diretrizes de tom e regras de delegação para cada agente, além de schemas de entrada para ferramentas e sugestões nominais de bases de conhecimento.
- **Provisionamento com 1 Clique**: Quando o usuário valida a proposta, pode aplicar a arquitetura diretamente no Workspace atual ou instanciá-la em um novo Workspace isolado, preenchendo credenciais e segredos em um modal seguro de importação.
- **Persistência de Sessões de Design**: Histórico de projetos e conversas de arquitetura armazenado no banco, permitindo retomar designs complexos a qualquer momento.

## User Stories

1. Como desenvolvedor (`builder`), quero descrever um problema de atendimento ou processo operacional em linguagem natural, para que a plataforma proponha automaticamente a estrutura ideal de agentes, ferramentas e gatilhos.
2. Como desenvolvedor, quero que o Solution Architect gere os prompts de sistema completos para cada agente da estrutura, garantindo que as instruções de delegação e o tom de atendimento já venham calibrados.
3. Como desenvolvedor, quero visualizar o grafo de topologia da solução sendo atualizado em tempo real na tela ao lado do chat, para validar visualmente a hierarquia de delegações antes de aplicar no ambiente real.
4. Como desenvolvedor, quero pedir refinamentos conversacionais (ex: *"adicione mais um agente para análise de fraude"* ou *"mude o modelo do agente triador para Claude 3.7"*), para que o arquiteto ajuste o Blueprint preservando o que já foi aprovado.
5. Como desenvolvedor, quero escolher se aplico a arquitetura proposta no Workspace atual (incrementalmente) ou se inicializo um novo Workspace exclusivo para ela.
6. Como desenvolvedor, quero que ferramentas sugeridas que demandem chaves de API sejam parametrizadas como variáveis e solicitadas de forma segura antes da gravação no banco.
7. Como administrador (`admin`), quero que o modelo de inteligência artificial usado pelo Solution Architect seja governado por variáveis de ambiente dedicadas no servidor (`ARCHITECT_PROVIDER` e `ARCHITECT_MODEL`), mantendo a infraestrutura de raciocínio padronizada e oculta de operadores.
8. Como desenvolvedor, quero ter acesso a sugestões de partida rápida (quick inspiration prompts) e a opção de carregar um template oficial existente na conversa para pedir adaptações à IA.
9. Como desenvolvedor, quero um painel com o histórico de sessões anteriores de arquitetura, para que eu possa pausar um planejamento e retomá-lo em outro momento ou descartar rascunhos obsoletos.
10. Como administrador, quero que operadores de atendimento (`operator`) e visualizadores (`viewer`) tenham o acesso ao Solution Architect bloqueado na navegação e nos endpoints da API, preservando a governança técnica da plataforma.
11. Como auditor de segurança, quero que o diálogo e o raciocínio do Solution Architect rodem em endpoints dedicados sem poluir o histórico de execuções (`runs`) de clientes nem gerar ferramentas não autorizadas em segundo plano.

## Implementation Decisions

- **Mecanismo de Raciocínio Desacoplado**:
  - Endpoint dedicado no backend com suporte a streaming de eventos SSE (`/api/v1/architect/sessions/{session_id}/chat`).
  - O arquiteto não cria agentes no banco diretamente durante o diálogo; seu produto é puramente um rascunho vivo de `Blueprint YAML`.
  - O motor utiliza `ARCHITECT_PROVIDER` e `ARCHITECT_MODEL` (fallback para `DEFAULT_PROVIDER` / `DEFAULT_MODEL`), invisível na interface pública.
- **Introspecção de Workspace**:
  - O assistente recebe como contexto as ferramentas cadastradas no Workspace ativo, os canais disponíveis e o catálogo oficial de templates (`catalog.py`), reutilizando componentes já existentes quando pertinente.
- **Persistência de Sessões de Arquitetura**:
  - Nova tabela `architect_sessions`: `id` (UUID), `workspace_id` (FK), `user_id` (FK), `title`, `messages` (JSONB com histórico de turnos do chat), `draft_yaml` (Text com o estado mais recente do Blueprint), timestamps de criação e atualização.
  - Endpoints REST para gerenciamento de sessões: `GET /architect/sessions`, `POST /architect/sessions`, `GET /architect/sessions/{id}`, `PATCH /architect/sessions/{id}`, `DELETE /architect/sessions/{id}`.
- **Interface e Navegação Web**:
  - Nova tela `/architect` com layout dividido (Split View responsiva):
    - Esquerda: Chat interativo com histórico, botões de inspiração rápida e drawer retrátil de sessões anteriores.
    - Direita: Visualizador interativo de topologia (`TopologyGraph` adaptado para ler o rascunho em memória) com ações de "Aplicar Estrutura", "Copiar YAML" e "Exportar Blueprint".
  - Entrada de navegação na Sidebar no grupo `solutions` (`/architect` com ícone `SparklesIcon`).
  - Atalhos contextuais: botão "Projetar com IA" em `/topology` e botão "Customizar com IA" nos cards de `/templates`.
- **Governança RBAC**:
  - Endpoints protegidos com dependência FastAPI `RequireBuilderDep` (`admin` e `builder`).
  - Link na Sidebar condicionado à alçada via `minRole: "builder"`.

## Testing Decisions

- **O que faz um bom teste**: Validar o comportamento externo do sistema: garantia de que o endpoint de chat gera mensagens e payloads estruturados válidos, que o importador provisiona atomicamente a estrutura resultante, que usuários sem permissão recebem HTTP 403, e que o parser de rascunho de blueprint em memória não trava a renderização de nós no frontend.
- **Módulos Testados**:
  - Backend: rotas de `/architect/sessions`, serialização/desserialização de sessões, controle de alçada RBAC (`builder`/`admin` permitido, `operator`/`viewer` proibido) e validação do YAML gerado contra o schema oficial de Blueprints.
  - Frontend: cliente de API para sessões de arquitetura, renderização do split-view, isolamento de papéis e sincronização do grafo a partir do draft YAML.
- **Prior Art**:
  - Testes de Blueprints em `apps/api/tests/unit/test_blueprint_importer.py` e `test_api_blueprint_import.py`.
  - Testes de RBAC em `apps/api/tests/unit/test_api_rbac.py` e `test_api_workspace_members.py`.
  - Testes de UI e adaptabilidade em `apps/web/src/components/app-sidebar-nav.test.ts`.

## Out of Scope

- Geração de código Python arbitrário em sandbox para ferramentas (o arquiteto usa kinds existentes: `http`, `transform` declarativo, `mcp`).
- Deploy automático de infraestrutura em nuvem externa fora do ambiente Docker/Enxame.
- Ajuste e treinamento (*fine-tuning*) de pesos de modelos de LLM.

## Further Notes

O Solution Architect potencializa o ecossistema de Blueprints do Enxame, transformando a plataforma de um "painel de configuração agêntica" em um "estúdio de engenharia agêntica orientado por IA".
