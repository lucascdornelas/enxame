# 05: Inbox Operacional de Conversas e Histórico de Threads (/threads)

**What to build:** Implementar o painel operacional de atendimento `/threads` em duas colunas estilo Inbox, permitindo que operadores acompanhem as conversas ativas por canal e contato, visualizem o chat com distinção explícita entre mensagens públicas e notas internas privadas (Modo Piloto), e acessem links diretos para a respectiva Execução (`Run`) do agente para auditoria de tokens, ferramentas e custo.

**Blocked by:** 04: Gestão Visual de Canais e Conectores de Mensageria (/channels)

**Status:** ready-for-agent

- [ ] Nova rota e tela `/threads` integrada à Sidebar com layout responsivo em duas colunas (Inbox à esquerda e visualizador da conversa à direita).
- [ ] Coluna de Inbox: listagem de conversas ativas no workspace (`GET /api/v1/threads`), ordenadas cronologicamente por `last_message_at`, com identificador do contato (`external_contact_id`), nome do canal, preview do último texto e status (aberta/fechada).
- [ ] Filtro rápido por canal e campo de busca textual por identificador de contato ou número de telefone.
- [ ] Painel da conversa selecionada: linha do tempo em formato de chat com agrupamento de turnos e distinção visual para:
  - Mensagens do cliente (`direction: inbound`): balão à esquerda em tom neutro.
  - Respostas do agente (`direction: outbound`): balão à direita com destaque temático e indicação do modelo.
  - Notas internas de Modo Piloto: balão em destaque amarelo/âmbar com aviso "Nota Interna Privada (Modo Piloto)", garantindo visibilidade clara para o operador de que a mensagem não foi enviada publicamente ao cliente.
- [ ] Botão ou link de auditoria em cada resposta do agente apontando diretamente para a Execução (`/runs/{run_id}`), permitindo inspecionar passos, tokens e ferramentas acionadas.
- [ ] Ação de controle do ciclo de vida da conversa: alternar status entre "Aberta" e "Encerrada".
- [ ] Testes de UI validando a seleção de conversas no Inbox, a renderização cronológica dos balões de mensagens, o destaque correto do Modo Piloto e a navegação para a tela de Execução.
