# Especificação: Interface Web para Canais, Workspaces, Inbox e Modernização de UX

Status: ready-for-agent

## Problem Statement

Com a evolução da Plataforma Enxame v3.0, os mecanismos fundamentais de multi-tenancy rígido (Workspaces), canais de mensageria e helpdesk (WhatsApp Cloud API, Telegram Bot API, Zendesk e Intercom) e persistência de conversas contínuas (Threads) foram totalmente implementados e testados no backend. No entanto, a interface web do usuário (`apps/web`) ainda não oferece controles visuais para operar essas capacidades:
1. **Falta de Gestão Visual de Workspaces**: Não há um seletor visual na interface para alternar entre diferentes Workspaces ou criar novos inquilinos, forçando a aplicação web a operar sempre no workspace estático padrão (`default`) e impossibilitando o uso de múltiplos ambientes isolados pela interface gráfica.
2. **Invisibilidade e Inacessibilidade de Canais**: Toda a configuração de canais externos e webhooks depende atualmente de chamadas diretas via curl ou Swagger, sem telas para operadores gerenciarem números de WhatsApp, bots do Telegram ou instâncias de Zendesk/Intercom com seus respectivos modos operacionais (autônomo vs. piloto).
3. **Ausência de Visualização de Conversas (Threads)**: Não há uma tela ou inbox operacional que permita aos operadores acompanhar as mensagens trocadas entre clientes externos e agentes, ler as notas internas do modo piloto ou inspecionar o histórico de interações em tempo real.
4. **Limitações e Gargalos de UX no Layout Atual**:
   - A navegação superior horizontal fixa por menu simples de texto (`header`) atingiu o limite de escalabilidade com a adição contínua de novas seções (Tools, Agents, Triggers, Knowledge, Contacts, Templates, Topology).
   - O sistema de modais (`Dialog`) possui largura máxima restrita e rígida por padrão (`sm:max-w-sm`), causando compressão visual severa e legibilidade prejudicada em telas com alto volume de informação estruturada, como o modal de detalhes completos dos templates oficiais (`TemplatePreviewDialog`), diagramas de topologia e formulários extensos.

## Solution

Entregar uma experiência visual de alta fidelidade e ergonomia que integre as capacidades da v3.0 ao painel web e modernize a navegação da aplicação:
1. **Navegação em Sidebar Moderna e Responsiva**:
   - Substituição do header superior horizontal por uma barra de navegação lateral (Sidebar) elegante e expansível/recolhível com ícones semânticos para cada seção operacional.
   - Posicionamento de elementos utilitários na base da Sidebar: alternador de idioma (PT-BR / EN-US) e tema (Dark / Light).
   - Menu móvel responsivo com gaveta deslizante (*sheet*) para visualização perfeita em telas menores.
2. **Seletor e Gerenciador de Workspaces (Multi-tenancy na UI)**:
   - Componente `WorkspaceSwitcher` integrado no topo da Sidebar, exibindo o workspace ativo, listando workspaces disponíveis e permitindo a criação imediata de novos workspaces através de modal assistido.
   - Propagação do workspace ativo via cookie seguro e header `X-Workspace-ID` em todas as requisições do proxy da interface para a API.
3. **Módulo de Gestão de Canais (`/channels`)**:
   - Tela de listagem com status operacional (ativo/pausado), tipo de canal, modo (autônomo vs. piloto com nota interna) e agente associado.
   - Formulário assistido e validado para cadastro e edição de canais com campos customizados por conector (Meta WhatsApp, Telegram, Zendesk, Intercom).
   - Exibição da URL de webhook dedicada e token de verificação gerados para configuração nas plataformas externas, com ações de cópia em 1 clique e alternância rápida de status.
4. **Inbox Operacional de Conversas e Histórico de Threads (`/threads`)**:
   - Painel de visualização e monitoramento de conversas ativas por canal e contato externo.
   - Timeline da conversa destacando claramente mensagens de entrada do cliente (`inbound`), respostas automáticas do agente (`outbound`) e notas internas privadas geradas em modo piloto.
   - Vinculação direta de cada turno à respectiva Execução (`Run`) do agente para auditoria de custo, latência e ferramentas acionadas.
5. **Sistema de Dimensionamento Flexível de Modais (`Dialog`)**:
   - Refatoração e extensão da primitiva visual `DialogContent` para suportar tamanhos padronizados através de prop tipada: `size="sm" | "md" | "lg" | "xl" | "2xl" | "full"`.
   - Aplicação imediata da variante expandida (`xl`/`2xl`) no modal de detalhes do template oficial (`TemplatePreviewDialog`), oferecendo amplo respiro visual para o diagrama da arquitetura, badges de metadados, prévia de variáveis e fluxo de delegação.

## User Stories

1. Como operador do sistema, quero navegar entre as funcionalidades da plataforma através de uma barra lateral (Sidebar) fixa e moderna, para que a navegação seja intuitiva e acomode novas ferramentas sem poluição visual.
2. Como operador, quero poder recolher ou expandir a Sidebar, para maximizar o espaço útil de tela ao visualizar tabelas densas, timelines de execuções ou diagramas de topologia.
3. Como usuário móvel ou em telas compactas, quero acessar a navegação através de um menu gaveta responsivo, para poder operar o sistema em qualquer dispositivo.
4. Como usuário corporativo que gerencia múltiplos clientes, quero ver o nome e slug do Workspace atualmente ativo no topo da Sidebar, para ter certeza instantânea de qual ambiente estou manipulando.
5. Como usuário corporativo, quero abrir o seletor de Workspaces e alternar de inquilino com um clique, para que toda a interface recarregue exibindo exclusivamente os dados daquele tenant sem vazamento de informações.
6. Como administrador, quero criar um novo Workspace informando nome e slug único diretamente pelo seletor da Sidebar, para começar a provisionar agentes para um novo cliente sem recorrer a comandos de API.
7. Como operador de atendimento, quero acessar uma página de Canais (`/channels`) na Sidebar, para visualizar todas as integrações de mensageria e helpdesk conectadas ao meu workspace.
8. Como operador, quero cadastrar um canal do WhatsApp Business informando `Phone Number ID` e `Access Token`, para que meus agentes possam receber e responder clientes no WhatsApp.
9. Como operador, quero cadastrar um bot do Telegram informando o token fornecido pelo BotFather, para habilitar atendimento automático no Telegram.
10. Como operador de suporte, quero cadastrar uma integração com o Zendesk Support definindo subdomínio, e-mail de serviço e token de API, para que agentes auxiliem no tratamento de tickets.
11. Como supervisor de qualidade, quero configurar um canal de Zendesk ou Intercom no "Modo Piloto", para que as respostas dos agentes sejam postadas apenas como notas internas privadas para validação antes de falar com clientes finais.
12. Como operador, quero visualizar e copiar a URL do webhook do canal para colá-la com segurança nas configurações da Meta, Telegram ou Zendesk.
13. Como operador, quero pausar ou reativar um canal com um botão na listagem, para suspender temporariamente o recebimento de mensagens durante manutenções operacionais.
14. Como operador, quero excluir um canal existente com confirmação explícita, para remover conexões descontinuadas.
15. Como supervisor de atendimento, quero acessar uma tela de Conversas (`/threads`), para acompanhar todas as sessões de diálogo abertas entre contatos e agentes.
16. Como supervisor, quero filtrar conversas por canal ou buscar por identificador do contato (ex: número de telefone ou e-mail), para localizar rapidamente o histórico de um cliente específico.
17. Como operador, quero abrir uma conversa e ver o chat completo com a sequência cronológica de mensagens enviadas pelo usuário e respostas dadas pelo agente.
18. Como operador avaliando um atendimento em Modo Piloto, quero ver as notas internas com destaque visual diferenciado das mensagens públicas, para entender o raciocínio rascunhado pelo agente.
19. Como engenheiro de IA, quero clicar em um link ao lado de uma mensagem do agente na conversa para ir direto à tela de Execução (`/runs/[id]`), inspecionando tokens, ferramentas chamadas e custo do turno.
20. Como operador, quero encerrar ou reabrir uma conversa diretamente pela interface, para manter o controle do ciclo de vida dos chamados.
21. Como desenvolvedor de UI, quero que o componente `DialogContent` aceite a propriedade `size`, para escolher entre diferentes larguras de modal de forma declarativa e padronizada.
22. Como operador navegando na Galeria de Templates, quero clicar em "Ver Detalhes" de um template e ver o modal abrir com tamanho expandido (`2xl`), para que o diagrama da topologia, os agentes envolvidos e a lista de variáveis sejam legíveis sem barras de rolagem desnecessárias nem textos truncados.
23. Como usuário bilíngue, quero alternar o idioma da interface entre Português e Inglês na base da Sidebar, com todas as novas telas de canais, threads e workspaces traduzidas com fidelidade.
24. Como usuário com preferência de iluminação, quero alternar entre modo claro e escuro através do controle na Sidebar, com contraste visual balanceado em todas as novas telas.

## Implementation Decisions

### 1. Sistema de Layout e Sidebar
- **Novo Componente `AppSidebar`**:
  - Posicionado à esquerda em telas desktop (`md:flex md:w-64 md:flex-col md:fixed md:inset-y-0`).
  - Navegação organizada por grupos lógicos:
    - *Visão Geral*: Início (Dashboard), Topologia.
    - *Atendimento & Mensageria*: Canais (`/channels`), Conversas (`/threads`), Contatos & Memória (`/contacts`).
    - *Automação & Agentes*: Agentes (`/agents`), Ferramentas (`/tools`), Gatilhos (`/triggers`), Bases de Conhecimento (`/knowledge-bases`).
    - *Soluções*: Galeria de Templates (`/templates`).
  - Destaque do link ativo baseado no pathname atual (`usePathname()`).
  - Elementos de rodapé: `LocaleSwitcher` e `ThemeSwitcher` compactos.
  - Gaveta móvel (`MobileNavSheet`) utilizando o Radix Dialog/Sheet acionada por botão hamburguer no topo em dispositivos móveis.
- **Estrutura do Root Layout**:
  - `apps/web/src/app/layout.tsx` refatorado para acomodar a Sidebar fixa e o container de conteúdo principal à direita (`md:pl-64 flex flex-col flex-1`).

### 2. Contexto e Switcher de Workspace
- **Persistência de Contexto**:
  - Armazenamento do slug/id do workspace ativo via Cookie seguro (`enxame_workspace_id`).
  - O Route Handler de proxy (`apps/web/src/app/api/[...proxy]/route.ts`) lê o cookie da requisição e injeta automaticamente o cabeçalho `X-Workspace-ID: <id>` nas chamadas para a API FastAPI.
  - Quando nenhum cookie estiver definido, o proxy não envia header, mantendo o fallback transparente para o workspace `default` do backend.
- **Componente `WorkspaceSwitcher`**:
  - Dropdown menu no cabeçalho da Sidebar exibindo o nome do workspace atual com badge de status.
  - Lista os workspaces ativos obtidos via `GET /api/v1/workspaces`.
  - Ao selecionar um novo workspace: grava o cookie e dispara recarregamento de página para atualizar todas as consultas do workspace ativo.
  - Ação "+ Novo Workspace": abre diálogo modal com formulário para cadastrar `name` e `slug`. Ao submeter com sucesso (`POST /api/v1/workspaces`), seleciona o novo workspace imediatamente.

### 3. Gestão Visual de Canais (`/channels`)
- **Tela `/channels/page.tsx`**:
  - Tabela listando os canais cadastrados com colunas: Nome, Tipo (com badge/ícone: WhatsApp, Telegram, Zendesk, Intercom), Modo (Autônomo vs. Piloto), Agente Vinculado, Status (Ativo/Pausado) e Ações.
  - Botão principal "Novo Canal" abrindo diálogo de criação.
- **Formulário de Canal (`ChannelFormDialog`)**:
  - Seleção do tipo de canal com renderização dinâmica dos campos de credenciais:
    - *WhatsApp*: Número identificador (`phone_number_id`), Token permanente da Meta Graph API (`access_token`) e Token de verificação do Webhook (`verify_token`).
    - *Telegram*: Token do Bot (`bot_token`) e Segredo de Webhook (`webhook_secret`).
    - *Zendesk*: Subdomínio da conta (`subdomain`), E-mail do usuário de serviço (`email`), Token de API (`api_token`) e opção de Modo Piloto (`pilot_mode`).
    - *Intercom*: Token de acesso (`access_token`), Segredo do cliente (`client_secret`) e opção de Modo Piloto (`pilot_mode`).
  - Seletor de agente associado para responder às mensagens do canal (`agent_id`).
  - Visualizador de Webhook: exibe o endpoint completo gerado para configuração na plataforma externa (`https://<host>/api/v1/channels/<id>/webhook`) acompanhado de botão para copiar URL.
- **Ações de Controle**:
  - Alternador de pausa/ativação (`POST /api/v1/channels/{id}/pause` ou `PATCH`).
  - Exclusão com diálogo de confirmação.

### 4. Visualização de Conversas e Inbox de Mensagens (`/threads`)
- **Tela `/threads/page.tsx`**:
  - Layout dividido em duas colunas (estilo Inbox/Messenger):
    - *Coluna Esquerda*: Lista de conversas ordenadas pela data da última mensagem (`last_message_at`), com avatar do contato, identificador (`external_contact_id`), nome do canal e badge de status (aberta/fechada).
    - *Coluna Direita*: Painel detalhado da conversa selecionada.
- **Timeline de Mensagens da Thread**:
  - Renderização de balões de mensagens diferenciados:
    - Mensagens do cliente (`inbound`): alinhadas à esquerda em cor neutra.
    - Respostas do agente (`outbound`): alinhadas à direita com destaque temático e indicador do modelo de IA.
    - Notas internas (Modo Piloto): balão amarelo/âmbar com aviso "Nota Privada de Rascunho", visível apenas para operadores.
  - Cada mensagem gerada pelo agente traz link direto para a respectiva Execução (`Run`), permitindo auditoria instantânea de raciocínio, ferramentas acionadas e custo.
  - Botão de ação para alternar o status da conversa entre "Aberta" e "Encerrada".

### 5. Extensão de Tamanhos de Diálogo (`DialogContent`)
- **Refatoração da Primitiva `apps/web/src/components/ui/dialog.tsx`**:
  - Adição da propriedade `size?: "sm" | "md" | "lg" | "xl" | "2xl" | "full"` à interface de `DialogContent`.
  - Mapeamento de classes utilitárias responsivas:
    - `sm`: `sm:max-w-sm` (largura compacta para confirmações e alertas simples).
    - `md`: `sm:max-w-md` (largura padrão atual).
    - `lg`: `sm:max-w-lg`.
    - `xl`: `sm:max-w-2xl` (formulários intermediários).
    - `2xl`: `sm:max-w-4xl` (para diagramas, topologias, detalhes ricos e formulários multi-seção).
    - `full`: `sm:max-w-[calc(100vw-4rem)] max-h-[calc(100vh-4rem)]`.
- **Ajuste do `TemplatePreviewDialog`**:
  - Substituição da classe inline genérica por `size="2xl"`, permitindo que o diálogo de detalhes do template oficial aproveite a largura ampla na tela para exibir o diagrama de nós e arestas, a tabela de variáveis e os metadados de negócio com respiro visual equilibrado.

## Testing Decisions

- **O que faz um bom teste**: Avaliar o comportamento de interface e renderização a partir da perspectiva do operador humano, garantindo que o chaveamento de workspaces persista o contexto correto, que os formulários de canais validem credenciais de acordo com o conector selecionado, que a timeline de conversas diferencie notas internas de mensagens públicas e que as variantes de tamanho de diálogo apliquem as classes CSS corretas.
- **Módulos Testados**:
  - `WorkspaceSwitcher`: Renderização de lista de workspaces, submissão de novo workspace e atualização do cookie/contexto.
  - `AppSidebar`: Renderização de todas as rotas operacionais, indicação de rota ativa e acionamento da gaveta móvel.
  - `ChannelFormDialog`: Validação de campos obrigatórios específicos para cada conector (WhatsApp, Telegram, Zendesk, Intercom).
  - `ThreadViewer`: Renderização cronológica de mensagens, distinção de estilo de notas de modo piloto e presença de link para a respectiva Run.
  - `DialogContent`: Teste de snapshot/classes verificando que passar `size="2xl"` ou `size="sm"` injeta as classes de largura esperadas sem regressão nos diálogos existentes.
  - `TemplatePreviewDialog`: Validação da renderização expandida sem overflow indesejado.
- **Prior Art**:
  - Testes de componentes React e hooks em `apps/web/src/components/run-strip.test.tsx`, `apps/web/src/lib/forms.test.ts` e suíte de proxy em `apps/web/src/app/api/[...proxy]/route.test.ts`.

## Out of Scope

- Conexão via WebSocket direto cliente-servidor para chat em tempo real sem refresh/polling (SSE de runs já cobre atualizações de execução; polling padrão ou revalidação Server Actions é suficiente para a lista de threads nesta fase).
- Sistema de faturamento com cartão de crédito ou gateways de cobrança por workspace.
- Integração com provedores de autenticação externa (Google SSO, Auth0) no seletor de workspace.

## Further Notes

A unificação visual da Sidebar e a elevação de Canais, Conversas e Workspaces a itens de navegação de primeira classe consolidam o Enxame como um sistema operacional de IA para empresas, eliminando a dependência de chamadas manuais via Swagger e entregando uma interface profissional, coesa e pronta para produção.
