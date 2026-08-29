# enxame — Fase 5: verificação

**Data:** 29/08/2026. **Branch:** `feat/fase-5`.

`docs/2026-08-15-fase-5-construcao.md` abre dizendo que a Fase 5 foi construída e testada, mas
**nunca rodou ao vivo contra um provedor real, nem contra um Postgres**. Este documento é o
roteiro do fim daquele documento e da seção *Verificação* do plano, rodado — mais os dois itens
que sobraram do roteiro da Fase 4 (Task 2b do Bloco 0), que dependiam das telas redesenhadas do
Bloco B e por isso só podiam ser feitos depois delas.

**O que a verificação encontrou:** nenhum defeito de produto. Um bloqueio de ambiente (Avast
interceptando TLS dentro dos containers) e um limite de cota do provedor gratuito, ambos
contornados; e um engano meu de leitura da própria interface, corrigido inspecionando o DOM. Os
dois estão registrados abaixo porque o processo de verificação também é material.

---

## O roteiro

| # | Item | Resultado |
| --- | --- | --- |
| 1 | `0006` sobe, desce (a tabela some) e sobe de novo | ✅ PK composta, `UNIQUE(coordinator_id, alias)`, `CHECK` anti-auto-referência, `RESTRICT`/`CASCADE` assimétricos — os quatro exatamente como a §4.3 escreve |
| 2 | `make check-all` com a pilha de pé | ✅ 926 unitários + 127 integração (Postgres/Redis reais) + 208 web + `ruff`/`tsc`/`eslint`/`next build` |
| 3 | `make seed` em base limpa, duas vezes | ✅ primeira roda cria os sete registros (`get_forecast`, `weather-briefing`, `runbooks`, `runbook-reader`, `ops-briefing`, `worker.md`, o gatilho); segunda roda só loga `seed.done`. Gatilho segue `enabled=false`. Zero execuções disparadas |
| 4 | `delegate_to_x` como nome de ferramenta | ✅ recusado no cadastro, nos dois idiomas — `Recusado pelo servidor (HTTP 409): a tool with that name already exists` / `... já existe uma ferramenta com esse nome` (D3) |
| 5 | Montar um coordenador: sexto subagente, a si mesmo, um agente que já coordena, dois aliases iguais | ✅ as quatro recusas, ao vivo na tela de edição. O seletor "Adicionar subagente" **desaparece** ao atingir 5 (nem chega a tentar o sexto); o próprio agente e qualquer agente que já tenha subagentes **não aparecem** na lista de candidatos (auto-delegação e profundidade recusadas na origem, não só no servidor); alias duplicado devolve `HTTP 422: two subagents share an alias` |
| 6 | Executar o coordenador contra um provedor real, subagente em outro modelo, `runs.cost_cents` como soma | ✅ `coordenador-teste` (gemini-3.5-flash) → `verificacao-fase-4` (gemini-3.6-flash). Timeline: passo `delegation`, bloco recolhido "clima · passos: 1 · US$ 0,0005", `delegation_result` com `cost_cents: 0.0526` no preço do modelo do **subagente** (D9), resposta final consolidando os dois |
| 7 | Subagente apontado para ferramenta que falha | ✅ ferramenta descartável apontando para um endpoint que sempre responde erro; o subagente recebeu `[tool error] ...502...`, reportou o erro como texto, o coordenador continuou e decidiu o curso — execução `succeeded`, não morreu (D8) |
| 8 | `max_iterations` do subagente em 1 | ✅ `delegation_result.output`: *"The subagent stopped at its own iteration limit before finishing... Treat it as partial work rather than as the completed task."* — resultado parcial, nunca `IterationLimitExceeded` propagada |
| 9 | Excluir um agente que é subagente de alguém; arquivar e conferir o que a delegação faz | ✅ `DELETE` → `409 subagent_in_use`. `PATCH status=archived` é aceito mesmo em uso — o vínculo **permanece** no cadastro do coordenador (arquivar não desfaz a delegação; só o `RESTRICT` da FK impede o `DELETE`). O caminho de runtime — subagente arquivado é recusado na delegação — já está coberto por `test_an_archived_agent_cannot_be_delegated_to`, que passou nos 127 de integração |
| 10 | As sete telas nos três estados de tema e nos dois idiomas | ✅ ver seção própria abaixo — fecha também o item 4 pendente da Fase 4 |
| 11 | Trace de delegação no Langfuse, sub-grafo visível | ✅ `LangGraph → model → tools → delegate_to_clima → LangGraph (sub-grafo aninhado) → model → ChatGoogleGenerativeAI`, com custo por observação nos dois modelos |

**Item 2 da Fase 4 (reconexão do `EventSource`), o outro que tinha sobrado:** ✅ reiniciei o
container `api` no meio de uma execução com a tela do run aberta. A aba de rede mostra dois
pedidos a `/api/stream/<run_id>`: um `503` (durante o restart) seguido de um `200` — o
`EventSource` reconectou sozinho, mandou o `Last-Event-ID`, e a timeline terminou completa. É a
única peça central da Fase 1 que nunca tinha sido observada, e agora foi.

---

## As sete telas, nos três temas e nos dois idiomas

Painel, Ferramentas, Agentes (lista, formulário com a seção de subagentes, detalhe), Gatilhos,
Bases de conhecimento, e a timeline de uma execução — todas percorridas em `Sistema`/`Claro`/
`Escuro` e `English`/`Português`.

- **Tema.** `class="dark"` / `class="light"` chegam prontos no HTML do servidor conforme o
  cookie `NEXT_THEME`; `system` não escreve classe nenhuma. Conferido direto na resposta HTTP
  (`curl -b "NEXT_THEME=dark"` etc.), não só visualmente — não há como haver flash porque a
  classe nunca é decidida no cliente (D5).
- **Idioma.** Nenhum literal sem tradução encontrado nas quatro telas percorridas a fundo. O 409
  de nome duplicado (item 4) saiu traduzido nos dois idiomas.
- **Um engano meu, registrado porque quase virou um "defeito".** Nas Bases de conhecimento, o
  seletor de tema/idioma mostrava "Sistema" e "English" como se fossem a seleção ativa enquanto a
  tela renderizava clara e em português. Parecia inconsistência. Inspecionando as classes CSS: o
  item **sem sublinhado** (`text-foreground/70`) é o ativo; o sublinhado (`text-foreground/50
  underline`) marca as alternativas clicáveis — exatamente o oposto do que uma leitura rápida
  sugere. `Claro` e `Português` estavam corretos o tempo todo. Nenhuma mudança de código.

---

## O ambiente, não o produto

**Avast interceptando TLS dentro dos containers.** Toda chamada HTTPS de dentro de `api` e
`worker` falhava com `CERTIFICATE_VERIFY_FAILED` — o Avast Web/Mail Shield deste computador
inspeciona TLS até para tráfego de container, com uma CA que o Debian das imagens não conhece.
Confirmado direto: `openssl s_client` contra `generativelanguage.googleapis.com` devolveu um
certificado emitido por `Avast Web/Mail Shield Root`. Contornado **só para esta sessão**,
anexando a raiz do Avast (exportada do repositório de certificados do Windows) ao `cacert.pem` do
`certifi` dentro dos dois containers — não mexe na imagem, some no próximo `docker compose up
--build`. Nada aqui é do projeto: numa máquina sem esse antivírus interceptando TLS, a Fase 5
funciona sem esse passo.

**Cota gratuita do Gemini.** `gemini-3.5-flash` tem um limite de 20 requisições/dia no nível
gratuito, e a sessão de verificação — cadastros, sondagens de modelo, execuções — bateu nele
duas vezes (`429 RESOURCE_EXHAUSTED`). Um dos dois casos virou prova a favor da D8 em vez de
atrapalhar: a falha do **subagente** (item 8, no modelo trocado para `gemini-3.6-flash` depois de
esbarrar na cota do primeiro) e a falha *do próprio coordenador*, batendo na mesma cota ao tentar
responder depois da delegação, mostrando dois caminhos de erro diferentes tratados sem
derrubar o processo de verificação.

**Custo real gasto nesta verificação:** US$ 0,047 (4,70¢), em nove execuções reais contra o
Google — a maior parte no coordenador de teste.

---

## Artefatos deixados na instância

Mesmo raciocínio da Fase 4: nomeados para serem reconhecíveis, deixados de propósito.

| O quê | Nome | Situação |
| --- | --- | --- |
| Ferramenta | `broken_endpoint` | Aponta para um endpoint que sempre responde erro (item 7/8). Pode ser excluída |
| Agente | `test_fail_subagent` | `archived`, ex-subagente de `coordenador-teste` (item 8/9). Sem histórico de execução — pode ser excluído se algum dia deixar de servir de exemplo |
| Vínculo | `coordenador-teste` → `verificacao-fase-4` (alias `clima`) e → `test_fail_subagent` (alias `falha`) | O par `clima` é o mesmo desde a construção; `falha` ficou como exemplo de delegação para um subagente arquivado |
| Execuções | Seis em `coordenador-teste`, duas em `Analista de Clima`, uma em `verificacao-fase-4` | Histórico real de delegação, incluindo os casos de erro |
| >100 agentes de teste de integração | `hooked_*`, `coord_*`, `sub_*`, `ticker_*`, `streamer_*`, etc. | O mesmo trade-off que a Fase 4 já documentou: `make test-integration` escreve no banco da aplicação, não num descartável. Não foram limpos |

Os agentes de teste criados só para os quatro casos de recusa (`test_sub_1`..`6`, `test_coord`)
**foram excluídos** ao fim daquele bloco — não tinham histórico e não serviam de exemplo depois
de provado o ponto.

---

## O que isso fecha

Os nove itens do documento de construção listados como "sem observação" — migração `0006`,
delegação contra provedor real, `parent_step_id` preenchido, custo consolidado (D9), suítes de
integração, os dois itens herdados da Fase 4, e o `make seed` novo — **todos observados agora**.
A Fase 5 está pronta para ser considerada fechada.
