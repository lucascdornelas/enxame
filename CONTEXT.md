# enxame

Plataforma self-hosted de automação operacional com agentes de IA. Usuários cadastram
ferramentas, agentes, gatilhos e bases de conhecimento pela interface web; agentes rodam
quando gatilhos disparam.

## Language

**Topologia**:
A visão estática de como agentes, subagentes (delegação), ferramentas, gatilhos e bases de
conhecimento estão cadastrados e ligados entre si — o "mapa de fiação" do swarm, sem relação
com uma execução específica. Alvo da fase 6. Distingue visualmente Delegação de Encadeamento
(as duas arestas Agente→Agente do modelo, §5.2.1/§5.2.2 do spec), porque são relações
diferentes: Encadeamento permite ciclos por design (loop legítimo até `MAX_CHAIN_DEPTH`), então
o grafo completo não é uma árvore estrita, mesmo com layout em camadas tipo organograma.
_Avoid_: Harness (já usado no código para "test harness"; usar aqui criaria um termo
sobrecarregado com dois significados)

**Execução** (Run):
O que aconteceu numa chamada específica de um agente — sequência de passos, delegações e
chamadas de ferramenta, visível na timeline aninhada de `runs/[id]`. Distinta de Topologia:
Execução é sobre um evento passado; Topologia é sobre a configuração atual.

**Workspace**:
O espaço de trabalho isolado pertencente a uma conta ou cliente (multi-tenancy). Agentes,
ferramentas, bases de conhecimento, canais, conversas e execuções pertencem estritamente a
um Workspace. Não há compartilhamento de estado ou vazamento de dados entre workspaces.
_Avoid_: Harness (usar "Workspace" para o ambiente de recursos do cliente; "Harness" permanece
restrito ao código de teste do repositório).

**Canal** (Channel):
Configuração de conexão com uma interface de comunicação externa (ex: WhatsApp, Telegram,
Zendesk). Responsável por receber eventos/mensagens externas e despachar respostas dos agentes.

**Conversa** (Thread):
A sessão de diálogo contínua entre um usuário externo e o Workspace dentro de um Canal.
Persiste no tempo através de múltiplos turnos. Distinta de Execução: cada nova mensagem em uma
Conversa pode disparar uma Execução de agente, que consome e atualiza o histórico da Conversa.

**Blueprint**:
Pacote declarativo (JSON/YAML) contendo a definição completa de um fluxo agêntico (agentes,
prompts, schemas de ferramentas e ligações), usado para templates prontos (SDR, CS, Backoffice)
e exportação/importação de soluções.

**Solution Architect**:
O assistente inteligente integrado à plataforma responsável por conceber, planejar e propor
estruturas completas de automação (multi-agentes, subagentes, ferramentas, bases de conhecimento
e gatilhos) através de diálogo guiado com o usuário. Produz um rascunho vivo de Blueprint que pode
ser pré-visualizado em grafo e aplicado atomicamente no Workspace ativo.
_Avoid_: Meta-Agent (termo genérico e sobrecarregado; Solution Architect expressa com precisão seu papel no design de soluções do Workspace).

