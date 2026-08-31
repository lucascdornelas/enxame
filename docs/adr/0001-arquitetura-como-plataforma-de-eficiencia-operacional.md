---
status: proposta
data: 2026-08-30
---

# A arquitetura do enxame como base para eficiência operacional em atendimento, CS e backoffice/emissões

## Contexto

O `enxame` nasceu como projeto de estudo e portfólio (spec v2.1,
`docs/superpowers/specs/2026-08-09-enxame-design.md`): uma plataforma
auto-hospedada onde ferramentas, agentes, gatilhos e bases de conhecimento são
cadastrados pela interface web, e agentes executam automaticamente quando
gatilhos disparam.

A pergunta que este ADR resolve é diferente da que a spec resolve. A spec
decide *como construir* a plataforma. Este documento decide *se a forma que
ela tomou* — genérica, declarativa, orientada a gatilho — é a forma certa para
resolver um problema de negócio real: a operação manual e fragmentada em times
de **atendimento**, **CS (customer success)** e **backoffice/emissões**, onde
o trabalho é majoritariamente: receber um evento (chamado, pedido, prazo),
consultar 2–3 sistemas, aplicar uma regra, e responder ou registrar — hoje
feito por uma pessoa copiando dados entre abas.

O que está em jogo é a direção do que se constrói a seguir. Se a forma atual
serve, o esforço vai para conectores, cadência de gatilhos e auditoria — coisas
construídas *sobre* a arquitetura. Se não serve, a saída seria verticalizar
(um builder de fluxo conversacional para atendimento, por exemplo), o que
mudaria o núcleo e não a periferia. Nada na spec menciona atendimento, CS ou
backoffice: ela é deliberadamente genérica (D13, nomenclatura genérica), e é
justamente essa generalidade que este ADR sustenta ser um acerto, não uma
indefinição.

## Decisão

**Adotar a arquitetura descrita na spec v2.1, sem alteração de forma, como
base de um produto de automação operacional para times de atendimento, CS e
backoffice/emissões.** Nenhuma primitiva nova é necessária — o argumento deste
ADR é que **Ferramenta**, **Agente**, **Gatilho**, **Execução**, **Encadeamento**
e **Delegação** (glossário, spec §1.5) já cobrem a forma desses processos.

### Recapitulação da arquitetura

```mermaid
flowchart TB
    subgraph fora["Fora da plataforma"]
        SRC["Helpdesk · CRM · ERP<br/>emissor fiscal · canal do time"]
        LLM["Provedor de LLM<br/>Anthropic · OpenAI"]
    end

    subgraph plataforma["enxame (docker compose)"]
        WEB["web :3000<br/>Next.js — painel + BFF"]
        API["api :8000<br/>FastAPI — CRUD · ingress de webhook · SSE"]
        WORKER["worker<br/>Celery — executa runs e ingestão"]
        BEAT["beat<br/>Celery Beat — task tick a cada 60s"]
        PG[("postgres :5432<br/>+ pgvector")]
        REDIS[("redis :6379<br/>broker · pub/sub")]
        VOL[("volume<br/>documentos")]
        LANGFUSE["langfuse :3001<br/>tracing (opcional)"]
    end

    SRC -->|webhook| API
    WEB <-->|BFF + SSE| API
    API -->|enfileira execute_run| REDIS
    BEAT -->|agenda a task tick| REDIS
    REDIS -->|consome| WORKER
    WORKER -->|runs, passos, custo, vetores| PG
    WORKER -->|eventos da execução| REDIS
    REDIS -->|canal run:id:events| API
    WORKER -->|ferramenta http| SRC
    WORKER -->|inferência| LLM
    WORKER -->|documentos ingeridos| VOL
    WORKER -.->|trace| LANGFUSE
```

A task `tick` roda no próprio `worker`: é ela que seleciona gatilhos `cron`
vencidos, cria as execuções e varre execuções órfãs (§3.6). O `beat` só a
agenda.

Dentro de cada execução, o grafo é o mesmo para qualquer domínio — suporte,
financeiro ou logística — porque a diferença de domínio mora inteiramente em
**dados de configuração** (objetivo do agente, ferramentas anexadas, schema de
entrada), nunca em código:

```mermaid
flowchart LR
    START(["gatilho dispara"]) --> MODEL["model<br/>invoca o LLM"]
    MODEL -->|sem tool_call| END(["fim"])
    MODEL -->|tool_call comum| TOOLS["tools<br/>http · transform · search_knowledge_base"]
    MODEL -->|tool_call delegate_to_*| DELEGATE["delegate<br/>subagente, contexto isolado"]
    TOOLS --> MODEL
    DELEGATE --> MODEL
    MODEL -.->|max_iterations atingido| EXH(["exhausted"])
```

A delegação também é um `tool_call` — a aresta condicional após `model` roteia
por presença **e tipo** do `tool_call` (§3.5.2). O teto de iterações fecha o
ciclo de forma limpa, com status `exhausted` distinto de `failed`.

Isso é o que torna a plataforma reaproveitável entre times: o mesmo runtime
que hoje resolve "cadastre uma ferramenta HTTP e um agente" resolve, sem
alteração de uma linha de código, "consulte o ERP e responda o cliente".

## Modelo operacional: quem configura, quem mantém

A decisão de arquitetura pressupõe um modelo de operação explícito, que também
faz parte deste ADR: um **time de inovação** central — não cada time de
negócio individualmente — é o responsável por criar e manter os agentes,
ferramentas e gatilhos na plataforma. O papel do time de atendimento, CS ou
backoffice não é editar o `enxame` diretamente; é fornecer, em conversa com o
time de inovação, o conhecimento de domínio que vira configuração: qual
sistema consultar, qual é a resposta certa em cada caso, qual documento vale
como fonte na base de conhecimento.

A interface web (painel, §6.4) é o artefato de colaboração entre os dois
lados — não uma ferramenta de autoatendimento aberta a qualquer usuário de
negócio, ao menos nesta fase. Isso é compatível com o que a spec já assume, em
vez de exigir trabalho adicional:

- **Sem autenticação nem papéis diferenciados** (§1.3.2) — a plataforma já
  pressupõe um operador confiável único, o que neste modelo é o time de
  inovação, não o conjunto de times de negócio;
- **Cadastro de ferramenta e agente exige entender `input_schema`, templating
  e como redigir uma `description` que o modelo saiba interpretar** (§4.2.1)
  — trabalho de quem constrói automações, não de quem as usa no dia a dia;
- **A timeline auditável e o painel de custo** (§6.4, §5.5) são o canal pelo
  qual o time de inovação presta contas aos times de negócio sobre o que cada
  agente fez e quanto custou — sem isso, a confiança de um time de atendimento
  ou backoffice num agente que age em seu nome seria difícil de sustentar.

**Implicação para o roadmap.** Enquanto a plataforma permanecer
single-tenant e sem controle de acesso por papel, ela escala pelo número de
agentes que o time de inovação consegue manter, não pelo número de times de
negócio atendidos diretamente. Ferramentas e agentes tornam-se ativos
reutilizáveis entre times — uma ferramenta `consultar_pedido` cadastrada uma
vez serve tanto a um agente de atendimento quanto a um agente de backoffice —
e é isso que permite a um time pequeno e central atender múltiplas áreas sem
crescer proporcionalmente a elas. Caso o modelo evolua para autoatendimento
direto por cada time de negócio, a extensão necessária é autenticação e
controle de acesso por papel — hoje fora de escopo (§1.3.2) — não uma mudança
na forma do grafo, do modelo de gatilhos ou do modelo de ferramentas.

## Por que essa forma serve à eficiência operacional

O argumento não é "IA generativa ajuda operações" — isso é genérico demais
para justificar uma arquitetura específica. O argumento é que **cada
característica que a spec já decidiu por razões técnicas** resolve, sem
adaptação, uma dor concreta e recorrente nesses três times:

| Característica da plataforma (spec) | Dor operacional que resolve |
| --- | --- |
| **Ferramenta `http` declarativa** (§4.2.2) — qualquer API vira capacidade do agente sem escrever código | Times de atendimento/backoffice dependem de sistemas legados (ERP, CRM, emissor fiscal) com APIs já existentes, mas sem tempo de engenharia dedicado para integrá-los um a um |
| **Gatilho `webhook`** (§4.4) | "Chamado aberto", "pedido criado", "nota fiscal rejeitada" são eventos que já existem nesses sistemas — a plataforma reage a eles em vez de depender de alguém abrir uma tela |
| **Gatilho `cron`** (§3.6) | Conciliação diária, varredura de prazos, fechamento de fatura — tarefas de calendário que hoje são checklist manual |
| **Base de conhecimento com busca semântica** (§4.5, §5.4) | Respostas de atendimento e CS precisam citar política interna, FAQ e manual de produto — a busca é auditável (retorna o documento-fonte), não uma alucinação genérica |
| **Ferramenta `transform` sem execução de código** (§4.2.3) | Conciliação e agregação de dados (ex.: somar valores em atraso) sem abrir a superfície de risco de rodar código arbitrário de terceiros — relevante quando o dado é financeiro |
| **Encadeamento** (§5.2.1) | Um processo de backoffice raramente é uma etapa só: recebe → valida → emite → notifica. Cada etapa é um agente auditável, não uma caixa-preta monolítica |
| **Delegação** (§3.5.4, §5.2.2) | Um coordenador de atendimento pode acionar um especialista (financeiro, jurídico) só quando o caso exige, mantendo custo e contexto contidos |
| **Timeline de execução em tempo real** (§6.2, §6.4) | CS e backoffice são áreas de auditoria: "por que o sistema respondeu isso ao cliente" precisa ter resposta, passo a passo — P5 da spec ("o que o agente decidiu, e por quê, é visível") é exatamente o requisito de compliance dessas áreas |
| **Teto de custo por agente e auto-pausa** (§5.5) | Um agente de automação de emissões com regra errada não pode gerar uma fatura de API descontrolada da noite para o dia — o teto é a rede de segurança operacional, não só financeira |
| **Self-hosted, single-tenant** (§1.1) | Dados de cliente e financeiros de uma empresa não saem para um SaaS multi-tenant de terceiros — relevante para backoffice/emissões sob exigência de LGPD ou compliance setorial |

Em outras palavras: a plataforma não foi desenhada pensando nesses times, mas
o conjunto de primitivas que resolve "automação operacional genérica com
auditoria e teto de custo" é, por construção, o mesmo conjunto que resolve
"automação de atendimento/CS/backoffice com auditoria e teto de custo". Isso
não é coincidência — é a mesma classe de problema (evento → decisão
consultando sistemas → ação), e é a razão pela qual vale defender a forma
atual em vez de propor uma plataforma vertical nova.

## Protótipo: três cenários operacionais sobre a arquitetura atual

Nenhum destes cenários exige nó novo no grafo, tabela nova ou tipo de gatilho
novo. Cada um é montado inteiramente com as entidades da spec, para provar que
a forma já serve.

### Cenário 1 — Atendimento e CS: triagem de chamado

```mermaid
sequenceDiagram
    participant HD as Helpdesk (Zendesk/Intercom)
    participant EX as enxame
    participant KB as Base de conhecimento (FAQ/políticas)
    participant CRM as CRM/ERP (ferramenta http)
    participant ESP as Subagente "Especialista financeiro"

    HD->>EX: POST /hooks/{token} (chamado aberto)
    EX->>EX: cria run, gatilho webhook (§4.4)
    EX->>EX: agente "Triagem CS" inicia execução
    EX->>CRM: tool consultar_pedido(order_id)
    CRM-->>EX: status do pedido
    EX->>KB: search_knowledge_base("política de reembolso atraso")
    KB-->>EX: trecho + fonte (score, §5.4.2)
    alt caso padrão
        EX->>HD: tool responder_chamado(texto)
    else caso exige exceção financeira
        EX->>ESP: delegate_to_especialista_financeiro(task)
        ESP-->>EX: resultado (contexto isolado, §3.5.4)
        EX->>HD: tool responder_chamado(texto)
    end
    EX-->>EX: run succeeded → fire_completion_triggers (§5.2.1)
```

Encadeado a este agente, um gatilho `agent_completion` (§4.4) dispara um
agente "Auditoria de SLA" apenas quando o status é `succeeded`, que verifica
se o tempo de primeira resposta ficou dentro do prometido — sem acoplar essa
regra ao agente de triagem.

O diagrama mostra o agente respondendo ao cliente diretamente, que é o caso
final desejado. Num piloto, a configuração segura é a mesma topologia com a
ferramenta trocada: em vez de `responder_chamado`, uma ferramenta que grava a
resposta como **nota interna ou rascunho** no chamado, e a pessoa envia. A
diferença é de uma ferramenta cadastrada, não de arquitetura — o que também
expõe o limite tratado em "Consequências": a plataforma não tem passo de
aprovação como primitiva.

### Cenário 2 — Backoffice/emissões: conciliação diária

```mermaid
sequenceDiagram
    participant BEAT as Celery Beat (tick)
    participant EX as enxame
    participant ERP as ERP/emissor fiscal (ferramenta http)
    participant SLACK as Canal do time (ferramenta http)

    BEAT->>EX: gatilho cron 06:00 America/Sao_Paulo (§3.6)
    EX->>EX: agente "Conciliação de Emissões" inicia execução
    EX->>ERP: tool listar_emissoes_pendentes()
    ERP-->>EX: lista de notas/pedidos
    EX->>EX: tool transform (JMESPath) agrega divergências<br/>sobre o source_step anterior (§4.2.3)
    EX->>ERP: tool consultar_status_emissao(id) [por divergência]
    ERP-->>EX: status individual
    EX->>SLACK: tool notificar_backoffice(relatorio)
    EX-->>EX: run succeeded, custo e passos auditáveis em /runs/{id}
```

A ferramenta `transform` é o ponto relevante aqui: a agregação (somar valores
em atraso, agrupar por motivo de rejeição) roda sobre o resultado já
persistido do passo anterior (`source_step`, §4.2.3) — o agente nunca precisa
"pensar em Excel", e o dado bruto não trafega duas vezes pelo contexto do
modelo, o que mantém o custo previsível mesmo com centenas de linhas.

### Cenário 3 — Transversal: vigia de exceção entre times

Um agente coordenador "Vigia de Exceção", disparado por cron a cada hora, com
dois subagentes por delegação (§3.5.4): um especializado em "atraso de
entrega" (consulta logística) e outro em "divergência fiscal" (consulta ERP).
O coordenador decide qual acionar por chamado pendente, cada subagente roda em
contexto isolado, e o custo consolidado do conjunto ainda respeita um único
teto mensal (§5.2, tabela comparativa Encadeamento × Delegação) — o que
importa quando o mesmo orçamento de automação é compartilhado entre times que
antes tinham processos manuais desconectados.

## Alternativas consideradas

| Alternativa | Por que foi descartada para este caso de uso |
| --- | --- |
| Plataforma no-code genérica (Zapier, Make, n8n) com nó de agente de IA | O n8n já traz nós de agente com tool calling e o Zapier tem passos de IA — a lacuna não é o LLM, é a plataforma em volta dele: não há teto de custo por agente com auto-pausa, nem delegação com contexto isolado, nem histórico no vocabulário do domínio (raciocínio, recuperação com fonte, delegação) que sirva de trilha de auditoria para o time de negócio. Além disso a unidade de manutenção é o fluxo, não o agente: reaproveitar uma capacidade entre times vira copiar nós entre fluxos, em vez de anexar a mesma Ferramenta a outro Agente — exatamente a alavancagem que o modelo operacional acima depende |
| Plataforma de contact center com IA embutida (Salesforce Einstein, Zendesk AI) | Resolve bem *atendimento*, mas é vertical: não estende a backoffice/emissões sem um segundo produto, e é SaaS multi-tenant — reintroduz a dependência de dados saindo do ambiente da empresa (relevante para financeiro/fiscal) |
| Verticalizar o `enxame` num produto só de atendimento (abandonar a generalidade) | Perde exatamente a tabela de mapeamento acima: o motivo de a plataforma servir a três times diferentes é ela não saber, em código, que time está usando. Verticalizar reintroduziria acoplamento de domínio no núcleo, o que a spec já rejeitou por outra razão (D13, nomenclatura genérica) |
| Sandbox de código arbitrário para automações de backoffice (em vez de `transform` declarativo) | Cobriria mais casos de agregação, mas reabriria a superfície de execução de código de terceiros (§1.3.2) num domínio — financeiro/fiscal — onde o custo de um incidente de segurança é mais alto, não menor |

## Consequências

**A favor da tese.** Os três requisitos que costumam travar automação nesses
times — integrar com o sistema legado que já existe, poder explicar depois o
que foi feito, e ter um limite de gasto que não dependa de disciplina humana —
já são requisitos de primeira classe da spec (§4.2.2, §6.4, §5.5), não
features a adicionar depois.

Uma ressalva de honestidade: o custo por execução continua **proporcional ao
volume**, como em qualquer automação por LLM. A plataforma não torna o custo
sublinear; ela o torna observável por agente e interrompível por teto (§5.5).
O ganho econômico, se existir, vem da comparação com o custo da hora humana
no mesmo processo — e isso é exatamente o que um piloto precisa medir, não o
que este ADR pode afirmar.

**Limitações honestas, herdadas da spec, que este ADR não resolve:**

| Limitação | Impacto no caso de uso operacional |
| --- | --- |
| **Não há passo de aprovação humana como primitiva** | Um agente que responde ao cliente ou aciona uma emissão age sem revisão. Em CS e principalmente em emissões, parte dos casos exige revisão antes do ato irreversível. Hoje isso só se modela indiretamente: o ato final vira rascunho ou notificação (ferramenta `http` para o helpdesk ou canal do time) e a pessoa executa o passo irreversível. É a limitação mais relevante deste ADR para uso em produção, e a candidata mais forte a virar primitiva da plataforma |
| Sem autenticação, single-tenant (§1.3.2) | Cada time/empresa precisa de uma instância própria; não serve como produto SaaS multi-cliente sem uma fase de trabalho adicional (auth, RBAC, isolamento de dados) fora do escopo atual |
| `transform` não é Turing-completo (JMESPath, §4.2.3, D16) | Regras de negócio muito além de filtro/agregação/reshape (ex.: cálculo fiscal com tabela de exceções complexa) ainda exigiriam uma ferramenta `http` para um serviço existente, não uma automação pura na plataforma |
| Retomada de agente pausado por teto de custo é manual (§5.5) | Correto como rede de segurança, mas significa que um pico de volume legítimo (ex.: Black Friday no atendimento) também pausa o agente — a operação precisa de um responsável monitorando o painel, não é "configure e esqueça" |
| Sem deploy em nuvem gerenciado (§1.3.2) | Adequado para uma empresa que já opera infraestrutura própria; não é a escolha certa para um time sem operação de plataforma |
| Retenção e trilha de auditoria não têm política definida na spec | Backoffice/emissões tipicamente têm exigência regulatória de retenção (ex.: 5 anos para documentos fiscais no Brasil) — `run_steps` guarda tudo, mas política de expurgo/retenção precisa ser decidida antes de uso em produção real |

Nenhuma dessas limitações invalida a decisão. A maioria é escopo explícito e
documentado da spec (§1.3.2, "fora de escopo"); a de aprovação humana não é —
é uma lacuna que este ADR levanta pela primeira vez, porque só aparece quando
o uso passa de genérico para atendimento e emissões. Ainda assim, nenhuma é
limite da *forma* da arquitetura, apenas do que ainda não foi construído sobre
ela: um passo de aprovação seria um estado terminal novo de execução mais uma
retomada, não uma reformulação do grafo, do modelo de gatilhos ou do modelo de
ferramentas.

## Como esta decisão se valida

Enquanto o status for `proposta`, o que falta não é mais argumento — é um
piloto. A decisão passa a `aceita` quando, num único time (a recomendação é
backoffice/emissões, por ser o processo mais repetitivo e de critério de
acerto mais objetivo):

1. um processo real roda por 30 dias com gatilho automático, sem intervenção
   de configuração a cada execução;
2. o custo mensal do agente fica dentro do teto configurado, sem auto-pausa
   não planejada (§5.5), e comparável ao custo da hora humana que substituiu;
3. o time de negócio consegue, sozinho, abrir a timeline de uma execução e
   dizer se o agente acertou (§6.4). Se não conseguir, o requisito de
   auditoria foi atendido só na intenção;
4. o time de inovação atende um segundo processo reaproveitando ao menos uma
   Ferramenta já cadastrada.

Falha em (3) ou (4) não invalida o piloto: invalida a tese central deste ADR.
(3) derruba o argumento de auditabilidade, e (4) derruba o de alavancagem de
um time central pequeno — que são as duas pernas em que a defesa se apoia.

## Vocabulário

Os três cenários são descritos inteiramente com o glossário da spec (§1.5):
Ferramenta, Agente, Gatilho, Execução, Passo, Encadeamento, Delegação,
Coordenador. Nenhum termo novo foi necessário para o *sistema* — o que reforça
o argumento central: o vocabulário genérico já é o vocabulário certo para este
domínio de negócio.

Este ADR introduz um único termo novo, e ele não é do sistema:

**Time de inovação**:
O time que opera a plataforma — cadastra e mantém Ferramentas, Agentes e
Gatilhos — em nome dos times de negócio, que fornecem o conhecimento de
domínio mas não editam a configuração.
_Avoid_: "time de automação", "squad de IA" (a plataforma não presume nem
exige um time dedicado a IA).

Deliberadamente **não** foi adicionado ao `CONTEXT.md`: é um papel
organizacional do modelo operacional, não uma entidade do domínio, e nenhum
código jamais o referenciará. O `CONTEXT.md` é o glossário da linguagem que
aparece dentro do código.
