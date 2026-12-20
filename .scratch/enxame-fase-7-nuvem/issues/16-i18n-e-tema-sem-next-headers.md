# 16: i18n e tema sem next/headers

**Type:** grilling
**Status:** open
**Blocked by:** 15

## Question

Idioma e tema hoje são lidos do cookie **no servidor**. Numa SPA, de onde vêm?

Seis arquivos leem `next/headers`: `i18n/actions.ts`, `i18n/locale.ts`, `i18n/server.ts`,
`theme/actions.ts`, `theme/server.ts`, `theme/theme.ts`. Dois deles são `use server`, ou seja
server actions, que não existem fora do Next.

O que decidir:

- **Onde o idioma é resolvido.** No cliente ao montar (simples, e a primeira pintura sai no
  idioma errado), no BFF caso ele sobreviva, ou por build separado por locale.
- **O flash de tema.** Ler o tema no servidor é o que hoje evita a página piscar em claro antes
  de virar escura. Numa SPA isso volta, a menos que um script inline no HTML leia a preferência
  antes do primeiro paint. Decidir qual, e se o tema continua em cookie ou passa a
  `localStorage`.
- **Cookie x `localStorage`.** Se ninguém no servidor lê mais essas preferências, o cookie deixa
  de ter vantagem, e sai de toda requisição. Ganho pequeno, mas real.
- **O que acontece com `i18n/dictionaries.ts`** e seus testes: é lógica pura e deve sobreviver
  intacta. Confirmar que sim.
