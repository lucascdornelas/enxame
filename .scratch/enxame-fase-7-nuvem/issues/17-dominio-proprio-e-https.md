# 17: Domínio próprio e HTTPS

**Type:** grilling
**Status:** open
**Blocked by:** 15

## Question

Qual domínio, e como os pedaços ficam sob ele?

Bloqueado pelo 15 porque a resposta depende do desenho: se o Hosting reescreve `/api/**` para o
Cloud Run, tudo já está sob um domínio só e o problema quase desaparece. Se houver dois serviços
Cloud Run em domínios distintos, o cookie de sessão vira cross-site e o ticket 05 ganha uma
restrição que ele não tinha.

O que decidir:

- **Domínio próprio ou o domínio que o Hosting dá de graça?** Para um beta fechado o segundo
  pode bastar, e custa zero.
- **Onde `/hooks/{token}` atende.** É o único endpoint que sistemas externos chamam, e a URL vai
  parar na configuração de webhook de terceiros: precisa ser estável e não mudar de host num
  redesenho futuro.
- **Certificado e renovação**: o que Hosting e Cloud Run fazem sozinhos.
- **Se o `api` ficar com ingress interno** (ticket 05), confirmar que o rewrite do Hosting
  alcança um serviço interno, ou o desenho não fecha.

## Context (do ticket 01, resolvido em 2026-09-07)

O timeout de 60 segundos do Firebase Hosting muda a premissa deste ticket. "Se o Hosting
reescreve `/api/**`, tudo já está sob um domínio só e o problema quase desaparece" **deixou de
ser verdade para o tráfego dinâmico longo** — SSE e uploads grandes não sobrevivem ao rewrite.

Então este ticket volta a ter conteúdo: provavelmente existe mais de um host no desenho final, e
com isso o cookie de sessão volta a ser questão (ticket 05). Um domínio próprio com subdomínios
sob o mesmo domínio-pai é a saída óbvia, e precisa ser decidida aqui, não assumida.
