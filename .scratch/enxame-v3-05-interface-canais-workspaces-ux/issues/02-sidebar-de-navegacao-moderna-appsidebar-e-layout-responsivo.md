# 02: Sidebar de Navegação Moderna (AppSidebar) e Layout Responsivo

**What to build:** Substituir a barra horizontal superior de navegação por uma Sidebar vertical moderna e responsiva à esquerda, agrupando as rotas em categorias conceituais (Visão Geral, Atendimento, Automação, Soluções) com ícones semânticos, destaque de rota ativa, utilitários de tema e idioma acoplados na base, e menu móvel gaveta (*sheet*) em telas compactas.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Componente `AppSidebar` fixado à esquerda em desktops (`md:w-64`), com hierarquia visual clara, logotipo do Enxame e links de navegação agrupados por áreas de domínio (*Visão Geral*, *Atendimento & Mensageria*, *Automação & Agentes*, *Soluções*).
- [ ] Ícones adequados da biblioteca `lucide-react` e badges de contagem ou status para cada link de navegação.
- [ ] Detecção visual e estilização em destaque do item de menu atualmente ativo baseado na URL (`usePathname()`).
- [ ] Rodapé da Sidebar integrando versões compactas dos componentes `LocaleSwitcher` (PT-BR / EN-US) e `ThemeSwitcher` (Dark / Light).
- [ ] Menu móvel responsivo acionado por botão no cabeçalho em telas compactas, abrindo a Sidebar completa em gaveta deslizante (*sheet*) e fechando ao navegar para uma rota.
- [ ] Refatoração do `RootLayout` para acomodar a Sidebar fixa e o container principal de conteúdo à direita com rolagem independente e margens consistentes.
- [ ] Testes unitários validando a renderização dos links da Sidebar, a correta marcação da rota ativa e a abertura/fechamento do menu móvel.
