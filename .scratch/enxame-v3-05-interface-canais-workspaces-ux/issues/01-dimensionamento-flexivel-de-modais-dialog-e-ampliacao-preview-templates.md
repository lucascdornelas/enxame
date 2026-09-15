# 01: Dimensionamento Flexível de Modais (Dialog) e Ampliação do Preview de Templates

**What to build:** Permitir que diálogos e janelas modais na interface web aceitem diferentes tamanhos padronizados através da prop `size`, e aplicar imediatamente o tamanho ampliado (`2xl`) no diálogo de detalhes completos dos templates oficiais (`TemplatePreviewDialog`), viabilizando a visualização confortável do diagrama de arquitetura e da tabela de variáveis sem compressão lateral.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Extensão da primitiva `DialogContent` no componente de UI para suportar a propriedade tipada `size?: "sm" | "md" | "lg" | "xl" | "2xl" | "full"`, mapeando para classes responsivas de largura máxima adequadas.
- [ ] Preservação do comportamento padrão (`md` / `sm:max-w-sm`) quando nenhuma propriedade `size` for passada, garantindo que nenhum diálogo existente na aplicação sofra regressão visual.
- [ ] Atualização do componente `TemplatePreviewDialog` na tela de templates para utilizar `size="2xl"`, aproveitando o espaço útil de tela expandido.
- [ ] Adaptação do preview da arquitetura, do fluxo de delegação e da listagem de variáveis dentro do modal ampliado, mantendo espaçamento visual equilibrado e barra de rolagem limpa quando o conteúdo exceder a altura da tela.
- [ ] Testes unitários com Vitest/Testing Library cobrindo a injeção das classes corretas de cada variante de tamanho em `DialogContent` e a renderização do modal ampliado sem quebras de layout.
