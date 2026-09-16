# Especificação: FinOps, Rate Limiting por Workspace e Failover de Modelos

Status: ready-for-agent

## Problem Statement

Na operação contínua com agentes de IA em ambientes de produção:
1. **Riscos de Contas Descontroladas**: Hoje existe apenas o teto mensal por agente individual. Se um cliente ou usuário mal-intencionado enviar milhares de mensagens em um canal, o Workspace inteiro pode acumular centenas de dólares em faturas de API de LLM sem que haja um teto orçamentário global por tenant.
2. **Indisponibilidade por Falha de Provedor**: Se a Anthropic ou a OpenAI sofrer instabilidade temporária (HTTP 503 / 529 / 429 de sobrecarga), os agentes falham silenciosamente na conversa com o cliente, gerando atrito e perda de confiança na automação.
3. **Falta de Previsibilidade e Métricas de Uso**: Administradores de agências ou empresas não conseguem saber com facilidade a distribuição de custos por canal ou contato para precificar serviços ou identificar gargalos operacionais.

## Solution

Criar uma camada de governança financeira, resiliência e rate limiting para o Enxame:
1. **Teto Orçamentário e Rate Limiting por Workspace**:
   - Configuração de orçamento mensal máximo (`monthly_budget_cents`) e teto de mensagens por minuto/dia no Workspace.
   - Quando o Workspace atingir 80% do teto: alertas visuais no painel e disparos de webhook de notificação (ex: alerta no Slack).
   - Quando atingir 100%: novas execuções são pausadas com status `workspace_budget_exceeded` e os canais respondem com mensagem amigável de indisponibilidade temporária.
   - Limitador de taxa (Rate Limiter) via Redis em janela deslizante para proteger contra rajadas de webhooks ou ataques de negação de serviço.
2. **Failover Automático e Resiliência de LLMs**:
   - Configuração de modelos de contingência na entidade de agentes (`fallback_models`: lista ordenada de provedor/modelo).
   - Se a chamada do modelo primário falhar com erros transientes (`429 Too Many Requests`, `503 Service Unavailable` ou timeout), o adaptador de LLM tenta automaticamente o próximo modelo da lista (ex: Claude 3.5 Sonnet -> Gemini 1.5 Pro -> OpenAI GPT-4o-mini).
   - O passo na timeline da run registra explicitamente que ocorreu um failover para auditoria.
3. **Dashboard de FinOps e Relatórios de Custo**:
   - Visualização gráfica de consumo acumulado no mês por Workspace, com quebra por agente, por canal e por modelo de LLM.
   - Estimativa de margem operacional e projeção de custo para o final do mês corrente baseada no ritmo diário.

## User Stories

1. Como gestor financeiro de um Workspace, quero definir um teto orçamentário mensal em dólares (ex: $50,00), para ter certeza de que o uso dos agentes não ultrapassará meu orçamento aprovado.
2. Como gestor, quero receber uma notificação quando meu Workspace atingir 80% do orçamento, para poder avaliar a recarga antes que os atendimentos sejam pausados.
3. Como operador de atendimento, quero que meu agente continue respondendo aos clientes mesmo se a Anthropic sofrer uma lentidão temporária, mudando automaticamente para o Gemini sem que o cliente perceba a queda.
4. Como auditor, quero ver na linha do tempo da execução se ela utilizou o modelo primário ou um modelo de contingência (failover), para entender desvios de qualidade ou custo.
5. Como administrador da plataforma, quero limitar a taxa de mensagens por segundo de cada canal (ex: max 20 msg/min por número de WhatsApp), para evitar abusos e banimentos das plataformas de mensageria.
6. Como dono de agência que revende automações, quero exportar um relatório de custos mensais detalhado por cliente/workspace em CSV/JSON, para faturar corretamente meus clientes.

## Implementation Decisions

- **Tabela `workspaces` com Governança Orçamentária**:
  - Novos campos em `workspaces`: `monthly_budget_cents` (inteiro nullable), `budget_alert_threshold` (padrão 80), `rate_limit_per_minute` (inteiro, padrão 60), `paused_due_to_budget` (booleano).
  - Tabela `workspace_usage_aggregates`: agrega diariamente `cost_cents`, `input_tokens`, `output_tokens` e `message_count` por workspace.
- **Interceptador de Custo no Ingress**:
  - O serviço de enfileiramento de webhooks e tarefas Celery verifica se `current_month_cost_cents >= monthly_budget_cents`. Se sim, rejeita o disparo e notifica o log.
- **Mecanismo de Failover no Adaptador de Chat Models (`adapters.chat_models`)**:
  - Novo método resiliente `invoke_with_fallback`: recebe o modelo principal e a lista de fallbacks cadastrada no agente.
  - Trata exceções de rede e códigos HTTP 429/500/503 com retry e chaveamento imediato para o modelo reserva antes de levantar erro na run.
  - Grava metadata `model_failover_triggered: true`, `original_model`, `fallback_model_used` no `Step` da execução.

## Testing Decisions

- **O que faz um bom teste**: Validar que um Workspace com orçamento estourado bloqueia novos disparos de agentes e que um mock que responde erro 503 no modelo principal chaveia com sucesso para o modelo secundário produzindo a resposta esperada.
- **Módulos Testados**:
  - `adapters.chat_models`: simular erro HTTP 503 no provedor 1 e validar que o provedor 2 é chamado e tem seu custo contabilizado corretamente.
  - Verificador de Custo: teste simulando run que ultrapassa o teto e certificando que o evento de bloqueio do workspace é disparado.
  - Rate Limiter no Redis: teste enviando requisições acima da janela permitida e verificando rejeição HTTP 429.
- **Prior Art**:
  - Testes de teto de custo por agente em `apps/api/tests/unit/test_agent_budget.py`.

## Out of Scope

- Integração nativa direta com gateway de cobrança por cartão de crédito (Stripe/Pagar.me) — faturamento é focado no controle de saldo e limites no produto.
- Arbitragem dinâmica de preços de LLM em tempo real (escolher o modelo mais barato em cada token).

## Further Notes

O failover de modelos combinado com o teto por workspace remove a última barreira de risco para a adoção do Enxame em empresas com contratos rígidos de nível de serviço (SLAs).
