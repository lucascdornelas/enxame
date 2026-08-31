# 02: Painel resumido ao clicar num nó

**What to build:** clicar num nó do grafo (agente ou gatilho) abre um painel lateral resumido,
sem sair da tela da topologia, com os dados principais da entidade e um link para a página de
edição completa já existente. O painel fecha sem navegar para fora de `/topology`.

**Blocked by:** 01 (Endpoint e grafo básico da topologia)

**Status:** ready-for-agent

- [ ] Clicar num nó de agente abre painel lateral com nome, status (ativo/pausado/arquivado),
      provedor/modelo, contagem de ferramentas, contagem de bases de conhecimento e a lista de
      subagentes
- [ ] Clicar num nó de gatilho abre painel lateral com tipo, habilitado/desabilitado e, quando
      `cron`, a expressão configurada
- [ ] O painel traz um link para a página de edição completa da entidade (`/agents/[id]` ou
      equivalente para gatilho)
- [ ] Fechar o painel mantém o usuário na página de topologia (não navega para fora)
- [ ] Strings novas do painel em `en-US.json` e `pt-BR.json`
