# 05: Onde a sessão mora

**Type:** grilling
**Status:** open
**Blocked by:** None

## Question

Google OAuth entra por onde, a sessão fica guardada onde, e quem a valida?

Decidir **em formato BFF, não em formato Next.js**: o ticket 15 pode fazer o BFF desaparecer, e
esta decisão precisa sobreviver a isso. Fale de "a camada que termina a sessão", e diga o que
acontece com ela nos dois desenhos.

Sub-decisões que precisam sair fechadas:

- **Cookie assinado (stateless) x sessão no servidor.** Stateless sobrevive a escalar a zero e a
  N instâncias sem estado compartilhado; sessão no servidor precisa de um lugar para morar, que
  é exatamente o Redis que o ticket 09 pode estar matando. Se stateless: onde mora a chave de
  assinatura, e como se revoga uma sessão antes de expirar?
- **Quem termina a sessão.** Hoje o `web` já é BFF de tudo por `app/api/[...proxy]/route.ts`, e
  o `api` nunca é alcançado pelo browser. Se o BFF morre (ticket 15), a FastAPI passa a terminar
  a sessão e a ser pública-mas-autenticada. Os dois desenhos são viáveis; escolher decide se o
  `api` fica com ingress interno ou público.
- **`/hooks/{token}` continua público.** É o ingress de webhook, autenticado pelo próprio token
  na URL, e sistemas externos chamam. Qualquer desenho tem que abrir essa exceção
  explicitamente, e ela é a razão pela qual "trancar o api" nunca é total.
- **A API é chamada de dois lados.** O browser (via BFF ou direto) e o `worker`, que não tem
  sessão nenhuma. Confirmar que o worker não passa pelo caminho autenticado: hoje ele fala com
  o banco direto, não com a API, mas isso precisa ser verificado, não assumido.
- **CORS.** `config.py` traz `DEFAULT_CORS_ORIGINS` apontando para localhost:3000 com um
  comentário longo explicando que, sem autenticação, a recusa do browser é a *única* proteção.
  Com autenticação esse raciocínio muda, e reescrever o comentário faz parte desta decisão.

Consultar: `apps/web/src/app/api/[...proxy]/route.ts`, `apps/api/src/enxame/config.py`,
`apps/api/src/enxame/api/routes/hooks.py`.
