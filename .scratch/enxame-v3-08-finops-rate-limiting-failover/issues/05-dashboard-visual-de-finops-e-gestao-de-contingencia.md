# 05: Dashboard Visual de FinOps e Gestão de Contingência na UI

**What to build:** Entregar o painel visual de governança financeira `/finops` na interface web do Enxame, oferecendo aos gestores visualização gráfica completa de custos por Workspace, gráficos de pizza e barras com quebra por agente/canal/modelo, barra de progresso do orçamento mensal com alertas coloridos aos 80% e 100%, projeção estimada até o fim do mês e botão de download do relatório em CSV. Adiciona também na tela de edição do Agente (`/agents`) o configurador visual da lista de modelos de contingência (fallback) com ordenação por prioridade.

**Blocked by:** 01: Governança Orçamentária e Teto de Custos por Workspace, 03: Failover Automático e Resiliência de Provedores de LLM, 04: Agregação Diária de Consumo, Projeção e Exportação de Relatórios

**Status:** ready-for-agent

- [ ] Nova rota e página `/finops` na interface web integrada à navegação da Sidebar:
  - Card de Orçamento Mensal: valor gasto vs teto aprovado com barra de progresso com gradiente de alerta (verde -> amarelo aos 80% -> vermelho aos 100%).
  - Card de Projeção Mensal: estimativa de gasto projetado com base no ritmo diário atual.
  - Gráfico de barras temporais com evolução do custo diário ao longo do mês.
  - Gráficos de distribuição (pie/donut chart) quebrando o consumo por:
    - Agente (quais agentes consumiram mais créditos).
    - Canal de Atendimento (WhatsApp vs Telegram vs Web).
    - Provedor / Modelo de LLM (Claude vs Gemini vs GPT-4o).
  - Botão "Exportar Relatório (CSV)" para download direto do arquivo gerado pelo backend.
- [ ] Interface de Configuração de Failover na tela de edição do Agente (`/agents`):
  - Seção "Modelos de Contingência (Failover)" no formulário do agente.
  - Permite adicionar múltiplos modelos reservas e reordenar a prioridade de acionamento.
- [ ] Testes de UI validando a renderização dos gráficos de FinOps, o feedback visual dos thresholds de alerta orçamentário e a interação com o formulário de contingência de modelos.
