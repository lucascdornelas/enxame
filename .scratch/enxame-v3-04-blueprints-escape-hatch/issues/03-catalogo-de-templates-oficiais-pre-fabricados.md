# 03: Catálogo de Templates Oficiais Pré-fabricados (Galeria de Soluções Prontas para o Mercado)

**What to build:** Implementar uma galeria visual e um acervo robusto de templates oficiais canônicos de alto valor de mercado ("Plug & Play Solutions"). Os templates cobrem casos de uso que geram ROI imediato para empresas (Vendas, Atendimento L1/L2 com ações, Operações Financeiras, DevOps/SRE e RH), demonstrando toda a potência da arquitetura do Enxame (orquestração multiagente, RAG com bases de conhecimento, ferramentas HTTP/Transform, aprovação humana e gatilhos de cron/webhook).

**Blocked by:** 02: Validação e Importação Atômica de Blueprints com Assistente de Variáveis

**Status:** completed

## Portfólio de Templates Oficiais do Catálogo

### 1. Vendas & Growth (Revenue Generation)
- **`sdr-qualificacao-agendamento` (SDR B2B Autônomo com Enriquecimento e Agendamento)**:
  - *Problema do mercado:* Leads chegam de formulários/anúncios e demoram horas para receber contato, esfriando a oportunidade.
  - *Topologia:* 
    - Gatilho Webhook (recebe dados do lead).
    - Agente Pesquisador/Enriquecedor (HTTP Tool buscando dados da empresa/LinkedIn).
    - Agente Qualificador (aplica regras BANT/MEDDIC sobre porte, verba e urgência).
    - Agente de Agendamento (consulta slots disponíveis via Google Calendar/Calendly e envia convite).
    - Sincronização via webhook para CRM (HubSpot, Pipedrive ou RD Station).
- **`reativacao-leads-churn-recovery` (Reativação de Contas e Recuperação de Churn)**:
  - *Topologia:* Gatilho Cron mensal ou webhook de cancelamento. Agente Analista cruza histórico de consumo no ERP/SaaS e Agente Negociador cria abordagem persuasiva personalizada por e-mail/WhatsApp com oferta sob medida.

### 2. Atendimento & Customer Success (Retention & CS)
- **`cs-suporte-l1-l2-acoes` (Suporte L1/L2 Resolutivo com RAG e Ações Transacionais)**:
  - *Problema do mercado:* Chatbots tradicionais dão respostas genéricas e não resolvem nada além de passar links de FAQ.
  - *Topologia:*
    - Agente Triador (classifica sentimento, criticidade e intenção).
    - Agente Especialista RAG (consulta base de conhecimento com documentação de produto e políticas).
    - Agente de Execução Transacional (ferramentas HTTP para 2ª via de boleto/Pix, rastreio de entrega ou reset de credencial).
    - Roteamento com Handoff Humano: se o sentimento for crítico (NPS baixo/reclamação grave) ou a intenção exceder a alçada do bot, compila dossiê com resumo e dispara webhook/ticket para operador humano.
- **`reclame-aqui-brand-guardian` (Monitoramento de Crise e Resposta a Reclamações Públicas)**:
  - *Topologia:* Webhook disparado a cada nova menção pública. Agente Jurídico/Compliance analisa severidade, consulta histórico de tickets do cliente e rascunha resposta amigável em tom corporativo para aprovação da gerência.

### 3. Backoffice, Financeiro & Operações (Cost Killers)
- **`conciliacao-fiscal-bancaria` (Conciliação e Auditoria Autônoma de Notas e Extratos)**:
  - *Problema do mercado:* Analistas financeiros gastam semanas conferindo planilhas, notas fiscais e extratos bancários manualmente.
  - *Topologia:*
    - Gatilho Cron diário / Webhook de recebimento de documentos.
    - Agente Parser (extrai e padroniza dados de XML/PDF de notas fiscais via Transform Tool).
    - Agente Auditor (cruza lançamentos do extrato com contas a pagar/receber no ERP).
    - Agente Notificador de Discrepâncias (identifica divergência de centavos, duplicidades ou tributos divergentes e publica relatório no Slack/Teams).
- **`cobranca-amigavel-pix` (Régua de Cobrança Preventiva e Negociação com Pix)**:
  - *Topologia:* Monitora títulos prestes a vencer ou em atraso leve. Emite mensagens de lembrete com tom adaptável ao perfil do pagador e gera payload dinâmico de cobrança Pix sem atrito.

### 4. Tecnologia & DevOps (Engineering Operations)
- **`sre-oncall-incident-responder` (Triagem de Alertas e Resolução N1 para SRE)**:
  - *Topologia:* Gatilho Webhook de Datadog/Sentry/PagerDuty. Agente de Diagnóstico puxa logs de erro e commits recentes no GitHub; Agente RAG consulta runbooks de infraestrutura; Agente Executor aplica ações seguras pré-aprovadas (ex: flush de cache, restart de worker) ou monta war-room briefing para os engenheiros.

### 5. RH & People Care
- **`onboarding-buddy-rh` (Copiloto de Onboarding e Dúvidas Corporativas)**:
  - *Topologia:* Atende dúvidas de novos funcionários via RAG (benefícios, férias, políticas de TI e conduta) e executa régua de acompanhamento nos primeiros 30 dias de empresa.

---

## Itens de Implementação da Tarefa

- [x] Estrutura do acervo de templates: criação do diretório `apps/api/src/enxame/blueprints/templates/` contendo arquivos YAML versionados e validados para cada fluxo do portfólio oficial.
- [x] Metadados ricos por template:
  - `slug`, `title`, `summary`, `category` (Vendas, Atendimento, Financeiro, DevOps, RH), `difficulty` (Iniciante, Intermediário, Avançado).
  - `estimated_setup_time` (ex: "5 minutos").
  - `required_integrations` (ex: "Google Calendar, Slack, HubSpot").
  - `roi_highlight` (frase de impacto com ganho econômico/operacional do fluxo).
  - `architecture_preview`: nós, agentes e conexões para renderização de diagrama resumido.
- [x] Endpoints de Catálogo na API:
  - `GET /api/v1/blueprints/templates`: listagem filtrável por categoria, busca textual e tags.
  - `GET /api/v1/blueprints/templates/{slug}`: detalhes completos, schema de variáveis exigidas e conteúdo integral do Blueprint para importação.
- [x] Galeria de Templates no Painel Web (`apps/web/src/app/templates/` ou modal na criação de Workspace):
  - Filtros por categoria com badges visuais.
  - Cards atraentes com ícone, título, resumo do problema resolvido, tempo estimado e tags de integrações.
  - Gaveta/Modal de Preview: visualização do diagrama de agentes envolvidos, ferramentas utilizadas e variáveis que serão solicitadas.
- [x] Ação de Provisionamento em 1 Clique ("Usar Este Template"):
  - Transfere o Blueprint diretamente para o Assistente de Importação Atômica (Issue 02).
  - Usuário apenas preenche os valores das variáveis sinalizadas (ex: URL da API, token do webhook) e clica em "Criar Fluxo".
- [x] Testes automatizados na suíte de CI:
  - Teste unitário iterando sobre todos os arquivos `.yaml` em `templates/` garantindo conformidade com o schema Pydantic `Blueprint`.
  - Teste de integridade referencial certificando que nenhum template oficial possui agentes desconexos, ferramentas inválidas ou variáveis não parametrizadas.
