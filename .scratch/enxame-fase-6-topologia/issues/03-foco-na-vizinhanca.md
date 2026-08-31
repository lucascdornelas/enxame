# 03: Foco na vizinhança

**What to build:** um botão "focar aqui" dentro do painel resumido recorta a visão do grafo
para mostrar só o nó selecionado e seus vizinhos diretos (origem e destino de qualquer aresta,
de qualquer tipo); um botão "ver tudo" volta à visão geral completa. A lógica de recorte é uma
função pura em `lib/topology.ts`, testável sem renderizador.

**Blocked by:** 02 (Painel resumido ao clicar num nó)

**Status:** ready-for-agent

- [ ] Botão "focar aqui" no painel troca a visão do grafo para mostrar só o nó selecionado e
      seus vizinhos diretos
- [ ] Botão "ver tudo" volta à visão geral completa a partir da visão de foco
- [ ] `focusNeighborhood(graph, nodeId)` em `lib/topology.ts` é uma função pura testada
      isoladamente em `lib/topology.test.ts`, incluindo o caso de um nó sem vizinhos (retorna só
      ele mesmo)
- [ ] A visão de foco recalcula o layout em camadas só para o subconjunto exibido
- [ ] Strings novas ("focar aqui" / "ver tudo") em `en-US.json` e `pt-BR.json`
