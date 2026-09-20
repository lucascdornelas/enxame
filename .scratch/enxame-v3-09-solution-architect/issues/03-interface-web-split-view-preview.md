# 03: Interface Web do Solution Architect (Split View Chat + Preview em Tempo Real)

**What to build:** Entregar a página dedicada `/architect` na interface web. A tela implementa uma visão dividida (Split View): no painel esquerdo, o chat conversacional com sugestões rápidas de inspiração (quick prompts), balões de mensagens com markdown e histórico retrátil de sessões anteriores; no painel direito, o renderizador dinâmico da topologia em grafo de nós (`TopologyGraph`) que interpreta o rascunho de Blueprint YAML em memória e exibe a arquitetura em tempo real à medida que o arquiteto sugere novos nós e conexões.

**Blocked by:** 02: Motor de Raciocínio do Solution Architect com Introspecção e Geração de Blueprints

**Status:** ready-for-agent

- [ ] Métodos e tipos de cliente de API no frontend (`lib/api.ts`):
  - Listar, criar, carregar, atualizar e deletar sessões de arquitetura.
  - Enviar mensagem de chat para a sessão de arquitetura ativa.
  - Parser/conversor de Blueprint YAML para nós e arestas de topologia em memória (`TopologyNode[]`, `TopologyEdge[]`).
- [ ] Nova página `/architect` com layout dividido (Split View responsivo):
  - Painel esquerdo (Chat):
    - Lista de mensagens do arquiteto e do usuário com suporte a markdown e blocos de código.
    - Barra de entrada de texto com botão de envio e indicador de digitação/raciocínio.
    - Chips de partida rápida (quick inspiration prompts) quando a conversa estiver no início.
    - Drawer/gaveta retrátil para alternar entre sessões anteriores, iniciar novo projeto ou excluir rascunhos.
  - Painel direito (Visualizador de Topologia em Tempo Real):
    - Renderização do grafo com base no `draft_yaml` atual.
    - Barra de ferramentas com ações para alternar entre visualização de Grafo e visualização do código YAML bruto, além de botão para copiar YAML.
- [ ] Testes de componentes frontend e de conversão de Blueprint em nós visuais de topologia.
