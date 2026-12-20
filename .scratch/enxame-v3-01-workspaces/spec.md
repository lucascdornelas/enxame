# Especificação: Multi-tenancy e Isolamento de Workspaces

Status: ready-for-agent

## Problem Statement

Hoje o Enxame foi projetado como uma plataforma mono-operador (*single-tenant*). Todos os agentes, ferramentas, gatilhos, bases de conhecimento e execuções residem em um espaço global único. Na prática, isso impede que uma empresa atenda múltiplos clientes ou que diferentes departamentos (ex: Atendimento, Vendas, Financeiro) operem de forma independente com segurança. Se um cliente ou departamento cadastra suas credenciais de CRM, bases de documentos confidenciais ou regras de negócio, não há barreira que impeça outro usuário ou agente de acessar ou disparar esses recursos. Além disso, as buscas semânticas vetoriais misturam documentos de todos os contextos, criando riscos graves de vazamento de dados e alucinações cruzadas.

## Solution

Introduzir o conceito de **Workspace** como unidade de primeira classe e fronteira de isolamento estrito na plataforma. Todo recurso — Agentes, Ferramentas, Bases de Conhecimento, Gatilhos, Canais, Conversas e Execuções — pertence a exatamente um Workspace. O acesso à API exige autenticação vinculada a um Workspace ativo. O banco de dados PostgreSQL aplica particionamento lógico com `workspace_id` em todas as tabelas de entidades e índices relacionais e vetoriais compostos, garantindo que consultas relacionais e buscas de similaridade via `pgvector` sejam estritamente confinadas ao Workspace solicitante. A plataforma permanece simples de rodar localmente com `docker compose`, ao mesmo tempo em que suporta o provisionamento dinâmico de novos workspaces via API ou painel.

## User Stories

1. Como administrador da plataforma, quero criar um novo Workspace com nome e identificador único, para que uma nova empresa ou departamento tenha seu ambiente isolado.
2. Como administrador da plataforma, quero listar todos os Workspaces cadastrados, para que eu possa gerenciar a infraestrutura global.
3. Como administrador da plataforma, quero desativar ou suspender um Workspace, para que nenhuma nova execução seja disparada ou consuma recursos.
4. Como desenvolvedor integrador, quero autenticar minhas chamadas de API utilizando uma API Key vinculada ao meu Workspace, para que minhas requisições operem apenas no meu escopo.
5. Como operador de um Workspace, quero cadastrar Agentes e Ferramentas dentro do meu Workspace, para que eles não sejam visíveis nem utilizáveis por outros Workspaces.
6. Como operador de um Workspace, quero criar Bases de Conhecimento e fazer upload de documentos específicos, para que meus agentes busquem apenas informações da minha organização.
7. Como operador, quero que as buscas semânticas vetoriais (`search_knowledge_base`) filtrem automaticamente por `workspace_id`, para evitar vazamento de dados de outros clientes.
8. Como operador, quero visualizar apenas a timeline de execuções (`runs`) disparadas no meu Workspace, garantindo a privacidade dos processos internos.
9. Como operador de um Workspace, quero configurar tetos de custo mensais e diários específicos para o meu Workspace, para evitar gastos descontrolados com provedores de LLM.
10. Como desenvolvedor, quero que qualquer tentativa de acessar um recurso pertencente a outro Workspace retorne `404 Not Found`, para não revelar sequer a existência do recurso de outro tenant.
11. Como auditor de conformidade, quero garantir que segredos e credenciais de ferramentas (ex: chaves de CRM ou tokens de banco) fiquem estritamente isolados no escopo do Workspace.
12. Como engenheiro de dados, quero que as delegações de subagentes dentro de uma execução só possam acionar subagentes cadastrados no mesmo Workspace.
13. Como operador de atendimento, quero que os canais de mensageria (ex: conexões de WhatsApp e Telegram) fiquem vinculados ao meu Workspace, para que as mensagens dos meus clientes caiam no ambiente correto.
14. Como testador do sistema, quero que o seed padrão crie um Workspace padrão (`default`) ao rodar `docker compose up`, mantendo compatibilidade total com os critérios de aceite existentes (CA1 a CA6).
15. Como desenvolvedor, quero que as tarefas assíncronas no Celery carreguem explicitamente o `workspace_id` no payload da mensagem, para que a execução no worker mantenha o isolamento sem depender de estado global.

## Implementation Decisions

- **Modelo de Dados Relacional**:
  - Nova entidade `workspaces` contendo `id` (UUID), `slug`, `name`, `status` (`active`, `suspended`), `created_at` e `updated_at`.
  - Adição da coluna obrigatória `workspace_id` (chave estrangeira referenciando `workspaces.id`) em todas as entidades persistidas: `agents`, `tools`, `knowledge_bases`, `knowledge_documents`, `knowledge_chunks`, `triggers`, `runs`, `run_steps`.
  - Índices compostos `(workspace_id, id)` e `(workspace_id, status)` criados em todas as tabelas para assegurar isolamento eficiente e evitar scans globais.
- **Isolamento no `pgvector`**:
  - A tabela de chunks de conhecimento passa a conter `workspace_id`. Toda query de similaridade cosseno/L2 inclui obrigatoriamente a cláusula `WHERE workspace_id = :current_workspace_id` antes da ordenação vetorial, impedindo vazamento de vizinhança entre tenants.
- **Contexto de Autenticação e Resolução de Tenant na API**:
  - Middleware / Dependência FastAPI de resolução de Workspace: cada requisição é validada via header de autenticação (`Authorization: Bearer <api_key>` ou `X-Workspace-ID` em ambientes de desenvolvimento local).
  - O objeto de contexto do tenant é injetado no `request.state` e consumido pelas dependências dos repositórios de banco de dados.
  - Qualquer repositório de domínio recebe o `workspace_id` injetado e aplica o filtro em todas as operações de SELECT, INSERT, UPDATE e DELETE.
- **Isolamento nos Workers Assíncronos**:
  - As tarefas Celery (`execute_run`, `ingest_document`, `tick`) recebem o `workspace_id` como parte integrante do envelope de parâmetros.
  - Durante a execução do grafo LangGraph e despacho de ferramentas, as buscas em banco usam o `workspace_id` contido no contexto da execução.
- **Compatibilidade com o Seed e Single-Tenant (CA1/CA2)**:
  - Uma migration inicial insere o Workspace `default` (slug: `default`, UUID fixo padronizado).
  - Todos os dados existentes no banco são migrados para o workspace `default`.
  - Sem configuração adicional de chave, chamadas locais na interface web assumem o workspace `default`, preservando o comportamento original do projeto.

## Testing Decisions

- **O que faz um bom teste**: Testes devem avaliar exclusivamente o comportamento externo da API HTTP e dos workers, validando se o isolamento de dados é garantido entre dois ou mais tenants distintos sem inspecionar internals.
- **Módulos Testados**:
  - API HTTP: Endpoints de CRUD de agentes, ferramentas, bases de conhecimento, gatilhos e histórico de runs.
  - Buscas vetoriais: Busca de conhecimento via endpoint e via ferramenta do grafo LangGraph.
  - Tarefas Celery: Execução de runs garantindo que um agente do Workspace A não consegue enxergar ou delegar para um agente do Workspace B.
- **Cenários Centrais**:
  - Criação de recursos idênticos em dois Workspaces diferentes (mesmo nome/slug) sem conflito de unicidade global.
  - Leitura cruzada: Autenticado como Workspace A, tentar GET, PUT ou DELETE em recursos criados no Workspace B, garantindo retorno `404 Not Found`.
  - Busca semântica: Ingerir um documento no Workspace A e um no Workspace B; disparar busca vetorial autenticado no Workspace A e validar que nenhum chunk do Workspace B retorna no resultado.
- **Arte Prévia**:
  - A suíte de testes de integração existente em `apps/api/tests/integration/test_api_agents.py` e `test_knowledge_search.py` servirá como base para as asserções parametrizadas por tenant.

## Out of Scope

- Sistema de cobrança, faturamento por cartão ou integração com Stripe/provedores de pagamento.
- Múltiplos níveis de permissões de usuário (RBAC granular como admin, editor, visualizador) dentro do mesmo Workspace — todo operador autenticado no Workspace possui privilégio total sobre aquele Workspace.
- Multi-region ou sharding de banco de dados físico por cliente.

## Further Notes

Esta especificação resolve a fundação necessária para todas as demais frentes da v3.0. Sem o `workspace_id` consolidado, qualquer canal ou conversa de WhatsApp misturaria sessões entre empresas clientes.
