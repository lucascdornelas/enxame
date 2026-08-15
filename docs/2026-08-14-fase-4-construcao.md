# enxame — Fase 4: registro de construção

**Data:** 14/08/2026.

> **Este documento não é uma verificação.** As fases 1, 2 e 3 fecharam com um documento de
> verificação porque cada uma foi exercida ao vivo, contra a pilha de pé e contra um provedor
> real, e o que esses documentos registram são os defeitos que só aparecem assim. A Fase 4
> foi construída e testada; **não foi executada ao vivo em nenhum momento**. O que segue é o
> que entrou e — a parte que importa mais — o que continua sem observação. O documento de
> verificação da Fase 4 ainda precisa ser escrito, depois de o roteiro do fim ser rodado.

Plano executado: `superpowers/plans/2026-08-14-enxame-fase-4.md`. Entregas F4.2, F4.4, F4.5 e
F4.6 da §8.1 (F4.1 e F4.3 saíram antecipadas na Fase 3), mais os dois pontos novos —
internacionalização e CRUD completo — e os quatro itens de urgência que
`2026-08-14-fase-3-verificacao.md` listou.

---

## O que entrou

| Bloco | Entrega | Onde |
| --- | --- | --- |
| A | `code` estável em toda recusa da API | `api/errors.py` e as 6 rotas |
| A | Locale por cookie, dicionários com paridade por tipo e por teste | `apps/web/src/i18n/` |
| A | As seis telas em en-US e pt-BR | 17 componentes, `lib/forms.ts`, `lib/knowledge.ts` |
| B | `PATCH`/`DELETE` completos em agente, ferramenta e base | `api/routes/`, `api/schemas.py` |
| B | `archived` como terceiro status | `domain/models.py`, `db/repositories.py` |
| C | Teto mensal: aviso, auto-pausa, `resume` com override | `domain/governance.py`, `services/cost_ceiling.py`, migração `0005` |
| C | `POST /runs/{id}/cancel` | `api/routes/runs.py` |
| D | Memória na tela; embedding por base; varredura de documento; sondagem de modelo | `apps/web/`, `api/routes/embedding_providers.py`, `api/routes/providers.py` |
| E | Painel do mês; `make seed`; Langfuse no compose; README | `api/routes/stats.py`, `enxame/seed.py`, `docker-compose.yml` |

**Suítes:** 861 testes unitários da API (740 ao fim da Fase 3), 176 no frontend (151).
`ruff check`, `ruff format --check`, `tsc --noEmit`, `eslint` e `next build` limpos.
`docker compose config` valida.

---

## Decisões que a execução fechou

| # | Decisão | Onde está escrita |
| --- | --- | --- |
| D1 | O teto é avaliado ao fim de cada execução, não por evento — uma execução pode ultrapassar | `domain/governance.py` |
| D2 | `resume` grava `cap_override_month`; sem isso o botão dura uma execução | `api/routes/agents.py` |
| D3 | Editar sem versionar; a execução de ontem é lida sob a configuração de hoje | `api/schemas.py:AgentPatch` |
| D4 | `DELETE` de agente só sem histórico; com histórico, arquivar | `api/routes/agents.py` |
| D5 | A API nomeia condições com `code`; o web as verbaliza | `api/errors.py` |
| D6 | Idioma em cookie, sem segmento de rota | `apps/web/src/i18n/locale.ts` |
| D7 | Modelos de edição proíbem campo desconhecido; os de cadastro, não | `api/schemas.py` |
| D8 | A task é publicada com o id da execução; sem coluna para a alça | `api/routes/agents.py:enqueue_run` |
| D9 | O painel é de um **mês**, não de um intervalo livre | `api/routes/stats.py` |
| D10 | `LANGFUSE_HOST` sem padrão | `adapters/tracing.py` |

**Desvio deliberado do plano: a `0005` não carrega `runs.celery_task_id`.** O plano previa uma
coluna como alça do cancelamento. Ao ligar a rota ficou claro que era cópia de um valor que já
existe: publicando a task **com o id da execução**, a alça é a própria chave primária. A coluna
seria escrita numa segunda instrução, deixando uma janela em que a execução existe e a alça não
— exatamente a janela em que alguém aperta cancelar.

**Desvio deliberado do plano: o painel é `?month=YYYY-MM`, não `?from&to`.** O teto é mensal
(§5.5), então gasto medido sobre qualquer outra janela e mostrado ao lado de um teto são dois
números diferentes na mesma linha.

**Correção a um fato da verificação da Fase 3.** Aquele documento atribuiu a urgência nº 1 a
`gemini-3.5-pro` "estar no catálogo". Não está, e `git log -S` mostra que nunca esteve. A
classe de falha é real — nada confere o catálogo contra o que a chave alcança — mas a leitura
errada sugeria que o reparo era editar a lista. Não é: um catálogo estático diz o que o código
sabe pedir e não sabe dizer a que uma chave tem direito. Por isso a sondagem pergunta ao
fornecedor.

---

## Dois defeitos que os testes expuseram durante a construção

### 1. Um teste de cancelamento que não testava nada

Os testes de `POST /runs/{id}/cancel` foram escritos **depois** da implementação — violação de
TDD que registro. A compensação foi verificação por mutação: quebrar a implementação de
propósito e conferir que os testes pegam.

O mutante que **removia** o `WHERE status IN ('pending', 'running')` da transição **passou**. O
duplo devolve `rowcount` de um sinalizador próprio e não avalia cláusula alguma, então o teste
"uma execução já terminada é recusada" provava apenas que o handler reage a `rowcount == 0`.
Sem a cláusula, um cancelamento sobrescreveria uma execução que já tinha sucedido — apagando a
resposta que o operador ia ler. Corrigido afirmando a cláusula no próprio statement.

### 2. Ler `Settings` dentro do runtime

A primeira versão do Langfuse construía o callback dentro de `LangGraphRuntime.stream`, que
chama `get_settings()`. Vinte testes do runtime quebraram na hora: eles dirigem a classe com
dublês e não têm `DATABASE_URL`. É a armadilha que este código-base documenta em três outros
lugares. Corrigido injetando os callbacks no construtor, como `soft_time_limit_exceptions` já
é injetado — a raiz de composição do worker é onde o ambiente existe.

---

## O que **não** foi verificado

Esta é a parte a ler antes de qualquer coisa.

1. **A migração `0005` nunca subiu nem desceu.** Nenhum Postgres a viu. `alembic history` a
   mostra como head e é só isso que se sabe.
2. **Os testes de integração não rodaram** em nenhum momento da fase — 114 desmarcados por
   padrão, todos precisando da pilha de pé. Isso inclui toda afirmação sobre o que o Postgres
   realmente faz: a soma do mês por agente, a cláusula do cancelamento, a cascata do
   arquivamento, o índice único de idempotência.
3. **O teto de custo nunca pausou um agente.** `apply_cost_ceiling` nunca correu com dados
   reais. Aviso, pausa, `resume` e override são afirmações de teste unitário sobre uma função
   pura e um dublê.
4. **Nenhuma execução real aconteceu na fase.** Nada foi executado contra um provedor: o
   catálogo não foi sondado, a memória não foi lida numa execução, o painel nunca somou uma
   linha que existisse de verdade.
5. **O cancelamento de uma execução em curso** nunca foi observado. A metade pendente é exata
   por construção; a metade em curso depende de `revoke(terminate=True)` matar o worker.
6. **A varredura de documento preso** nunca viu um worker morrer, e o `reingest` nunca releu um
   arquivo do volume.
7. **Langfuse nunca subiu.** A imagem `langfuse/langfuse:2` nunca foi baixada, o serviço nunca
   iniciou e nenhum trace foi enviado. `docker compose config` valida a sintaxe e nada além.
8. **`make seed` nunca rodou.** É idempotente por construção e por leitura, não por observação.
9. **A interface nunca foi aberta.** Nenhuma das seis telas traduzidas foi vista renderizada,
   em nenhum dos dois idiomas. Compilam e passam no `next build`; ninguém as olhou.

Duas lacunas menores, deixadas de propósito e marcadas em comentário:

- **O aviso de ciclo do cadastro de gatilho continua em inglês.** `describe_cycle` compõe a
  frase a partir de nomes de agentes e não anexa código, então não há o que consultar. Fechar
  exige a API mandar o ciclo como dado.
- **O fuso do formulário de gatilho** ainda inicializa com o fuso do contêiner no render do
  servidor, num cadastro novo. Um gatilho em edição usa o fuso armazenado, que é o caso que
  importa.

---

## Roteiro de verificação, para quando a pilha subir

Na ordem em que vale rodar. **Desligar todo gatilho herdado antes**, como a Fase 3 fez.

1. `0005` sobe, desce (as três colunas somem de `agents`) e sobe de novo.
2. `make check-all` com a pilha de pé — os 114 testes de integração.
3. `make seed` numa base limpa, duas vezes, conferindo idempotência e que **nada disparou**.
4. Trocar o idioma no header e percorrer as seis telas nos dois idiomas; forçar um 409 (nome de
   ferramenta duplicado) em cada um e conferir que o texto traduziu.
5. Editar um agente (objetivo, modelo, ferramentas), executar, conferir que usou a configuração
   nova. Editar só o provedor e conferir a recusa por par inválido.
6. Excluir um agente sem execuções (204); tentar com histórico (409); arquivar e conferir que
   some da lista, recusa execução e mantém a timeline.
7. Teto de 0,05 ¢ num agente: executar duas vezes — aviso na primeira, pausa na segunda com
   `monthly_cost_cap`. Retomar e conferir que a execução seguinte **não** repausa.
8. Cancelar uma execução pendente e uma em curso.
9. Matar o worker no meio de uma ingestão, esperar o tick, conferir `worker_lost` e reprocessar
   pelo botão.
10. Sondar um modelo alcançável e um que a chave não alcança.
11. Painel: conferir o custo por agente contra a soma das execuções na lista.
12. `docker compose --profile tracing up -d`, criar projeto, colar chaves, reiniciar o worker,
    executar, e conferir um trace.
13. **Observação sem tarefa:** com a timeline aberta, derrubar a rede alguns segundos e ver se o
    browser reconecta enviando `Last-Event-ID`. Continua sendo a única parte da Fase 1 cujo
    mecanismo central segue não observado.
