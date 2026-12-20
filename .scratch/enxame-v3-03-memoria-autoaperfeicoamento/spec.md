# Especificação: Memória de Longo Prazo e Ciclo de Autoaperfeiçoamento (HITL)

Status: ready-for-agent

## Problem Statement

Atualmente, cada execução (`run`) de um agente no Enxame é estritamente isolada e descartável: uma vez concluída, o agente não se lembra de interações passadas nem de preferências de um cliente específico. Se o mesmo cliente entrar em contato amanhã pelo WhatsApp ou abrir um novo ticket no Zendesk, o agente começará do zero, gerando atrito para o usuário e frustração operacional.
Além disso, não existe um mecanismo estruturado para a plataforma "aprender" com a operação real. Quando um operador humano atende uma exceção complexa ou corrige a resposta incorreta de um agente, esse conhecimento valioso fica perdido no log da execução, em vez de retroalimentar a base de conhecimento do Workspace. O knowhow da empresa permanece estático e depende de uploads manuais e lentos de novos arquivos de documentação.

## Solution

Implementar duas capacidades complementares que fecham o ciclo de inteligência operacional com Humano no Loop (HITL):
1. **Memória de Longo Prazo por Contato/Entidade**:
   - Um repositório de memória semântica e episódica associado ao contato externo (`external_contact_id`) dentro do Workspace.
   - O agente ganha a capacidade nativa de consultar e extrair fatos relevantes durante a conversa (ex: "cliente prefere faturamento no dia 10", "possui plano Pro com 5 licenças", "já reclamou de atraso de entrega no passado").
   - Essas memórias são recuperadas dinamicamente e injetadas no prompt do sistema como contexto do contato sempre que uma nova execução é disparada para aquele usuário.
2. **Ciclo de Autoaperfeiçoamento Curado (HITL Feedback Loop)**:
   - Toda execução realizada pode receber feedback do operador humano (avaliação positiva/negativa e texto de correção do desfecho).
   - Introdução da ação de **Promoção para Base de Conhecimento** (`promote_run_to_knowledge`): com um único clique ou via API, o operador transforma o caso resolvido (pergunta do cliente + etapas de investigação + resposta final correta) em um documento canônico na Base de Conhecimento do Workspace.
   - O documento passa automaticamente pelo pipeline de ingestão e vetorização (`pgvector`), tornando-se imediatamente acessível para todos os agentes do Workspace através de `search_knowledge_base`, prevenindo reincidência de erros e expandindo o knowhow operacional da empresa de forma contínua e segura.

## User Stories

1. Como operador, quero que meus agentes se lembrem de informações importantes compartilhadas por um cliente em atendimentos anteriores, para oferecer um atendimento personalizado e sem repetições.
2. Como cliente final, quero ser reconhecido pelo agente e não precisar repetir meus dados cadastrais ou preferências toda vez que chamar a empresa.
3. Como agente durante uma execução, quero ter uma ferramenta interna de memória para registrar um fato relevante sobre o contato que estou atendendo.
4. Como operador, quero visualizar no painel web o perfil de memórias registradas sobre um contato específico, podendo editar ou excluir memórias incorretas ou desatualizadas.
5. Como operador, quero avaliar uma execução com "polegar para cima" ou "polegar para baixo", para acompanhar a taxa de acerto dos agentes ao longo do tempo.
6. Como operador, ao avaliar negativamente uma execução, quero inserir a resposta ideal ou a instrução de como o caso deveria ter sido resolvido, registrando a correção na trilha de auditoria.
7. Como operador, quero clicar no botão "Promover para Base de Conhecimento" em uma execução bem resolvida, para que aquele caso vire um artigo de referência para atendimentos futuros.
8. Como administrador de conformidade, quero garantir que a promoção de casos para a Base de Conhecimento exija sempre aprovação humana explícita, evitando que alucinações ou informações incorretas sejam aprendidas automaticamente.
9. Como agente respondendo a um novo chamado, quero que a busca semântica em base de conhecimento recupere casos passados promovidos que sejam similares à dúvida atual, para orientar minha resposta com base em precedentes reais da empresa.
10. Como operador sob a LGPD, quero que seja possível expurgar todas as memórias de longo prazo vinculadas a um cliente específico mediante solicitação de esquecimento.

## Implementation Decisions

- **Modelo de Dados de Memória de Contato**:
  - Nova entidade `contact_memories`: `id` (UUID), `workspace_id`, `external_contact_id`, `channel_id`, `fact` (texto do fato resumido), `category` (`preference`, `context`, `constraint`), `source_run_id` (execução onde o fato foi identificado), `created_at`, `updated_at`.
  - Índice em `(workspace_id, external_contact_id)` para recuperação em sub-milissegundos.
- **Injeção e Extração de Memória no Grafo**:
  - Antes de invocar o nó principal do modelo, o runtime carrega os fatos ativos do contato e formata uma seção estruturada no prompt do sistema:
    `[Contato Conhecido: <external_contact_id> | Fatos Relevantes: ...]`.
  - Adição de nó ou ferramenta interna `record_contact_memory(fact: str, category: str)` disponível ao agente quando ele detecta novas preferências ou informações críticas do cliente.
- **Modelo de Feedback e Avaliação de Execuções**:
  - Nova entidade `run_feedbacks`: `id` (UUID), `workspace_id`, `run_id`, `rating` (`positive`, `negative`), `corrected_output` (texto opcional com a resposta ideal corrigida por humano), `operator_notes` (anotações internas), `created_at`.
  - Adição de status `promoted` na execução para indicar que o caso já foi incorporado ao conhecimento do workspace.
- **Pipeline de Promoção para a Base de Conhecimento**:
  - Endpoint `POST /api/v1/runs/{run_id}/promote-to-knowledge`.
  - Parâmetros aceitos: `knowledge_base_id`, `title` (opcional, com default sugerido a partir do resumo do chamado) e `content` (editável pelo operador, pré-preenchido com o par Pergunta/Problema original do cliente e Solução/Resposta auditada).
  - O endpoint invoca a criação de um `knowledge_document` na base selecionada, aciona a task existente `ingest_document` no Celery, gerando chunks e embeddings no `pgvector`.
  - A partir da conclusão da ingestão, a ferramenta `search_knowledge_base` passa a retornar o documento em buscas semânticas de casos análogos.

## Testing Decisions

- **O que faz um bom teste**: Validar o ciclo fechado de retenção de fatos e aprendizado de ponta a ponta: persistência de memória em um turno, reutilização do fato no turno seguinte, e a capacidade de um caso promovido virar fonte de consulta vetorial para execuções subsequentes.
- **Módulos Testados**:
  - Subsistema de Memória: Teste unitário e de integração salvando memórias via `record_contact_memory` e verificando que a execução seguinte do mesmo contato recebe o contexto no prompt.
  - Endpoint de Promoção: Testar `POST /api/v1/runs/{run_id}/promote-to-knowledge` verificando a criação do documento e a chamada assíncrona da task de ingestão.
  - Recuperação RAG de Casos Aprendidos: Testar que após a promoção do run, uma chamada à ferramenta `search_knowledge_base` com termos semanticamente próximos ao problema original retorna o documento promovido com score de relevância alto.
- **Prior Art**:
  - Reutilização da infraestrutura de testes de conhecimento em `apps/api/tests/integration/test_knowledge_search.py` e `test_memory.py`.

## Out of Scope

- Auto-fine-tuning ou retreinamento de pesos de modelos fundacionais com os dados de feedback (todo aprendizado se dá puramente em nível de contexto e RAG).
- Promoção 100% autônoma de conversas sem curadoria humana (o humano no loop permanece mandatório para garantir governança e conformidade).

## Further Notes

Esta abordagem entrega o benefício prático de agentes que "se aperfeiçoam com o tempo" sem os riscos de drift de comportamento e degradação de performance inerentes ao aprendizado não supervisionado. Toda memória e caso aprendido são rastreáveis, editáveis e deletáveis pelo operador a qualquer momento.
