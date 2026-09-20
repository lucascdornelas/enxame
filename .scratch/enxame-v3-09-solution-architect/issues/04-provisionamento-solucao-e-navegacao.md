# 04: Provisionamento da Solução (Workspace Atual ou Novo Workspace) e Integração de Navegação

**What to build:** Conectar o rascunho de Blueprint aprovado ao fluxo de provisionamento real da plataforma e integrar o Solution Architect em toda a experiência de navegação do Enxame. O desenvolvedor pode clicar em "Aplicar Estrutura" para injetar incrementalmente no Workspace atual ou instanciar um novo Workspace dedicado, informando segredos e variáveis solicitados. A Sidebar ganha o item "Arquiteto" no grupo Soluções (restrito a `builder`) e telas como `/topology` e `/templates` ganham atalhos diretos para projetar com IA.

**Blocked by:** 03: Interface Web do Solution Architect (Split View Chat + Preview em Tempo Real)

**Status:** ready-for-agent

- [ ] Modal de Provisionamento de Solução:
  - Disparado pelo botão "Aplicar Estrutura" no `/architect`.
  - Opções de destino: "Aplicar no Workspace atual" ou "Criar e aplicar em novo Workspace".
  - Identificação de variáveis requeridas no Blueprint com campos para preenchimento de tokens/chaves de API.
  - Execução atômica da importação e redirecionamento para o Workspace provisionado.
- [ ] Integração de Navegação e Atalhos:
  - Adição de item na Sidebar (`/architect`) no grupo `solutions`, utilizando `SparklesIcon` e protegido com `minRole: "builder"`.
  - Botão de atalho "Projetar com IA" no topo da tela de Topologia (`/topology`).
  - Botão de atalho "Customizar com IA" nos cards da galeria de templates (`/templates`), abrindo o arquiteto com o template pré-carregado no chat.
- [ ] Dicionários de internacionalização (`en-US.json` e `pt-BR.json`):
  - Traduções de todas as labels, botões, inspirações rápidas e mensagens do Solution Architect.
- [ ] Testes de integração e UI validando o fluxo de provisionamento, preenchimento de variáveis e regras de navegação por papel.
