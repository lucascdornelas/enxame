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
