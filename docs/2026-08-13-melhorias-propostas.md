# enxame — Melhorias propostas

**Data:** 13/08/2026, ao fim da Fase 1 e com o plano da Fase 2 escrito.

> **Estado, depois da Fase 2** (`2026-08-13-fase-2-verificacao.md`): os itens **1**
> (varredura de órfãs) e **2** (rotas `PATCH`) estão feitos. Os itens **6** (paginação) e
> **8** (custo por execução) ganharam a urgência que este documento previa — o primeiro cron
> entrou em produção e a verificação esbarrou na cota do provedor. O item **3** apareceu de
> novo no log dessa verificação. O resto continua como está escrito abaixo.

Lista de trabalho candidato, ordenada pelo quanto muda o projeto — não pelo esforço. Não é
um plano: nada aqui foi decidido, e cada item traz o porquê para que a decisão possa ser
tomada depois sem reconstruir o raciocínio.

**Contexto do estado atual:** Fase 1 concluída e verificada ao vivo (435 testes unitários,
26 de integração, 85 no frontend; fluxo ponta a ponta rodando contra Gemini). Fase 2
planejada em `superpowers/plans/2026-08-13-enxame-fase-2-gatilhos.md`, com três tipos de
gatilho — cron, webhook e conclusão de agente.

---

## Antes de qualquer funcionalidade nova

Três dívidas da Fase 1 que ficam mais caras assim que houver gatilhos gerando volume.

### 1. Varredura de execuções órfãs

Uma execução deixada em `running` por um worker morto é recusada por **toda** reentrega,
para sempre, porque `RunRepository.claim` só aceita `pending`. Recusar é a resposta certa —
aceitar seria reexecutar e pagar o provedor duas vezes — mas falta a outra metade: nada
varre as linhas velhas, e nada escreve `RunStatus.CANCELLED`, que existe no enum sem
escritor nenhum.

É a coisa mais próxima de dado corrompido que o sistema tem hoje.

**Já endereçado** na Task 2 do plano da Fase 2 (§3.6b da spec). Listado aqui porque a
dívida é da Fase 1, e porque se a Fase 2 for adiada esta parte não deveria ser.

### 2. Rotas `PATCH` — não existe nenhuma

Consequência concreta: `agents.status` e `tools.enabled` só mudam por SQL.

- O portão de agente pausado é testado, funciona, e **é inalcançável pela interface** — o
  teste de integração precisa escrever a coluna direto. `paused_reason` é uma coluna que
  nada consegue preencher.
- `enabled` é descrito como o kill switch do operador — é o que impede uma ferramenta de
  ser vinculada ao modelo na próxima execução — e não pode ser desligado depois do
  cadastro. A única alavanca sobre uma ferramenta viva é excluir, que dá 409 justamente
  quando ela está em uso, ou seja, exatamente quando se quereria desabilitar.

A Task 5 da Fase 2 escreve o primeiro `PATCH` da base (gatilhos). Vale levar agentes e
ferramentas na mesma leva.

### 3. Validar `model` contra o provedor

`provider: "anthropic", model: "gemini-2.5-pro"` é aceito com 201 e só falha na primeira
execução. Essa classe de erro já custou uma execução real na verificação da Fase 1: o
agente nasceu em `gemini-2.5-pro`, que o Google não serve mais a novos usuários, e a
descoberta veio como `404 NOT_FOUND` dentro do worker.

Um catálogo de modelos por provedor no `ProviderSpec` resolve, e encaixa onde a allow-list
de `provider_params` já mora.

---

## Confiabilidade

### 4. Harness de componente no frontend

Não há jsdom nem React Testing Library, então `timeline.tsx`, `run-trigger.tsx` e os
formulários **não têm teste nenhum**. O que se sabe deles veio de compilar, de tipar, e de
um Playwright contra uma API stub que não está commitado e não roda em CI.

Foi decisão proporcional quando a lógica pôde ser extraída para `lib/forms.ts` e testada
lá. Deixou de ser: a timeline é a tela principal do produto, e metade da guarda de duplo
submit são duas linhas de cola React que nenhum teste toca.

### 5. Retomada real do `EventSource`

O stream foi construído retomável por ordinal — `Last-Event-ID` encaminhado, cursor
`after` no histórico — e **nunca se viu um browser reconectar de fato**. Provou-se que a
rota encaminha o cabeçalho (com curl) e que o backend responde a partir do ponto certo; não
se provou que o browser o envia após uma queda.

É a única parte da Fase 1 cujo mecanismo central segue não observado.

### 6. Paginação em `/runs`

O cap de 50 é **global**, sem cursor e sem total. A partir da 51ª execução a interface não
alcança as antigas **e não dá sinal de que existem**. Filtrar por agente no cliente é pior
ainda: mostra zero execuções para um agente assim que houver 50 mais recentes de outros.

Com gatilhos cron, 50 execuções chegam em menos de uma hora.

---

## Produto

### 7. Editar e versionar agentes

Não há como mudar objetivo, guidance ou ferramentas depois de criado. Com encadeamento, um
pipeline vira algo que se ajusta — e ajustar hoje significa recriar o agente e perder o
histórico que liga as execuções a ele.

Versionar (em vez de só editar) importa porque o histórico de execuções passa a se referir
a um agente que mudou: sem versão, uma execução de ontem é lida sob a configuração de hoje.

### 8. Observabilidade de custo por execução

A coluna `runs.cost_cents` existe e **ninguém escreve nela**. Os tokens são contabilizados
(`input_tokens`, `output_tokens`, `cache_read_tokens`), então falta a tabela de preços e a
multiplicação.

Urgência vem da Fase 2: com cron e encadeamento, o gasto deixa de ser proporcional a
cliques e passa a ser proporcional ao **tempo**. O primeiro sinal de um ciclo mal
configurado deveria ser um número na tela, não uma fatura no fim do mês — sobretudo porque
o teto de custo mensal, que a spec trata como barreira final contra ciclos, é da Fase 4.

### 9. Reexecutar uma execução

Depurar hoje significa recriar o input à mão. Um "rodar de novo" com o mesmo input, ligado
à original por `parent_run_id`, é barato de construir e é o que se quer toda vez que algo
falha.

---

## Segurança — quando deixar de ser local

Nada aqui é urgente **enquanto** a instância roda na máquina do operador. Tudo vira urgente
no dia em que não rodar.

### 10. Autenticação

A Fase 1 assume ausência de login por decisão, e é isso que faz do `CORS_ORIGINS` restrito
a única defesa contra uma página hostil dirigir a instância. Duas coisas a lembrar quando
essa premissa cair:

- A lista de origens **não substitui autenticação**. Ela impede o preflight de uma
  requisição JSON, mas uma requisição *simples* (GET, ou POST `text/plain`) ainda alcança o
  handler — o CORS só impede a página **ler** a resposta. Vale hoje porque toda escrita é
  JSON ou DELETE; é a razão pela qual uma escrita via GET nunca pode ser adicionada.
- O ingress de webhook da Fase 2 já é um endpoint público por natureza, autenticado só pelo
  token. Ele chega antes da autenticação e precisa das mitigações próprias (limite de
  corpo, token regenerável, caminho fora do log).

### 11. Segredos de ferramenta no banco, cifrados

Hoje vêm de variáveis de ambiente com prefixo `TOOL_SECRET_`, o que significa **reiniciar o
container para cadastrar uma credencial**. Cadastrar credencial é operação de interface,
não de deploy.

---

## Recomendação de ordem

Itens **2 e 3** primeiro: são pequenos, são dívida da Fase 1, e a Task 5 da Fase 2 já toca
essa área do código. O item **1** vem junto da Task 2 da Fase 2 de qualquer forma.

Os itens **6 e 8** ganham urgência no dia em que o primeiro gatilho cron entrar em
produção, não antes — mas é bom que a decisão seja tomada antes, e não depois da primeira
fatura.
