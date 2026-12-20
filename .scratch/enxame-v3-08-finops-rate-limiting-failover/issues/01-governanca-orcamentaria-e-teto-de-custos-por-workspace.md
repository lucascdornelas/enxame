# 01: Governança Orçamentária e Teto de Custos por Workspace

**What to build:** Implementar controle financeiro e governança de gastos agregados no nível do Workspace. O administrador pode definir um teto orçamentário mensal (`monthly_budget_cents`) para o tenant. Ao atingir 80% do teto, o sistema dispara alertas visuais e emite evento SSE no painel; ao atingir 100%, novas execuções são bloqueadas com status `workspace_budget_exceeded` e mensagens amigáveis de sobrecarga temporária são retornadas nos canais, prevenindo faturas inesperadas de LLM.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Novos campos na entidade e tabela `workspaces`:
  - `monthly_budget_cents: int | None` (teto orçamentário mensal em centavos de dólar/real).
  - `budget_alert_threshold: int` (percentual de alerta, default 80).
  - `paused_due_to_budget: bool` (flag de bloqueio financeiro ativo, default false).
- [ ] Extensão das regras de governança (`enxame.domain.governance`):
  - Função avaliadora do spend mensal acumulado de todas as execuções de um Workspace.
  - Veredito de governança de workspace: `OK`, `WARN` (ao cruzar threshold) e `PAUSE` (ao estourar o teto).
- [ ] Interceptador de disparo no Ingress e no agendamento Celery:
  - Verificação de orçamento antes de iniciar nova execução de agente.
  - Se o workspace estiver com orçamento esgotado, a execução é rejeitada com código padronizado `workspace_budget_exceeded` sem chamar provedores de LLM.
- [ ] Emissão de evento SSE (`workspace_budget_alert`) via Redis para notificar a interface web quando o consumo ultrapassar 80% e 100%.
- [ ] Campos de formulário na gestão e edição de Workspaces na interface web permitindo configurar o teto orçamentário mensal.
- [ ] Testes unitários e de integração validando o cálculo de spend por workspace, o disparo do alerta aos 80% e o bloqueio de novas execuções aos 100%.
