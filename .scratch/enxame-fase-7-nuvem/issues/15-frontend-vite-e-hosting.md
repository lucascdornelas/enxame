# 15: Frontend Vite + Hosting — o BFF sobrevive?

**Type:** grilling
**Status:** open
**Blocked by:** 05

## Question

O frontend vira SPA em Vite sobre Firebase Hosting. A camada BFF continua existindo, ou o
Hosting reescreve `/api/**` direto para a FastAPI?

**Por que isso é mais que preferência.** Com SPA estática e rewrite do Hosting para o serviço
Cloud Run, o BFF pode desaparecer inteiro: o deploy vira Hosting (grátis) mais `api` mais o que
roda os jobs, que é **um serviço Cloud Run a menos** do que o desenho com Next.js, e
`app/api/[...proxy]/route.ts` some junto. Se o BFF sobreviver, ele é um segundo serviço com o
seu próprio cold start.

E há um ganho que não é de custo: hoje as páginas são server components que buscam dados **antes
de renderizar** (`app/agents/page.tsx` faz `await messages()` e um `Promise.all` de três
chamadas). Num deploy que escala a zero, o primeiro acesso espera o processo subir antes de
pintar qualquer coisa. Uma casca estática aparece na hora e só os dados esperam: a diferença
entre "está no ar" e "está quebrado" para quem vê a instância fria pela primeira vez.

O que decidir:

- **BFF morre ou sobrevive**, e a consequência direta sobre o ticket 05: se morre, a FastAPI
  termina a sessão e é pública-mas-autenticada.
- **O que substitui os server components.** Roteador, camada de dados e estado de carregamento
  em cerca de 25 arquivos de página e componente que hoje não têm nenhum.
- **O SSE**, hoje uma route handler do Next, passa a ser servido por quem? Amarra com o
  ticket 10.
- **Os testes que sobrevivem.** Os `lib/*.test.ts` (api, chains, forms, knowledge, runs,
  topology) são lógica pura em vitest e devem atravessar inteiros; as duas route handlers
  testadas só sobrevivem se o BFF sobreviver.
- **O que NÃO se reescreve.** Os componentes de `components/ui` são shadcn e são agnósticos de
  framework.

O `dynamic = "force-dynamic"` que várias páginas declaram existe porque *"the build should not
need a running API to compile a page"*. Numa SPA o problema deixa de existir, e vale registrar
que deixou.

## Context (do ticket 01, resolvido em 2026-09-07)

**O desenho "BFF morre, Hosting reescreve `/api/**` para a FastAPI" ganhou um furo real:
Firebase Hosting corta qualquer request em 60 segundos, com 504, sem exceção documentada para
streaming.** O SSE de uma run que dura até 600s não sobrevive a esse caminho, e o upload de
20 MiB também passa a ter um relógio.

Isso não mata o desenho, mas o transforma: ele deixa de ser "tudo sob um domínio pelo Hosting" e
passa a exigir uma decisão sobre **o que não passa pelo Hosting**. As formas que sobram:

- Hosting serve o estático e reescreve o CRUD; o **stream** (e talvez o upload) vai direto para
  o domínio do Cloud Run — o que reintroduz o problema de cookie cross-site que o ticket 17
  tinha como resolvido, e devolve peso ao ticket 05.
- Domínio próprio mapeado direto no Cloud Run para tudo, com o estático servido de lá ou de um
  bucket — sem Hosting no caminho de nada dinâmico.
- BFF sobrevive como serviço Cloud Run, e o Hosting serve só o estático.

**Confirmar antes de decidir:** o documento de research registra explicitamente que *não foi
confirmado* se `text/event-stream` recebe tratamento diferente do timeout de 60s — a nota da
Google é escrita de forma incondicional, mas ninguém testou. É um teste de meia hora e ele
decide o desenho: vale rodar antes de resolver este ticket.

Também: não há número oficial de cold start por runtime. O argumento de "casca estática aparece
na hora" continua válido em forma, mas a magnitude do ganho é medição nossa, não fato citável.
