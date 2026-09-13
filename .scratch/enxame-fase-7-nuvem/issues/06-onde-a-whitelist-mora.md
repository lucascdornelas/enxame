# 06: Onde a whitelist mora

**Type:** grilling
**Status:** open
**Blocked by:** 05

## Question

A lista de e-mails autorizados é configuração de ambiente ou linha de banco?

O mapa já fixou que auth é **portão na borda**: nenhuma entidade Usuário, nenhum `owner_id`.
Isso empurra para variável de ambiente, no padrão que `config.py` já usa para `cors_origins`,
inclusive o `NoDecode` mais validador de split, que existe exatamente porque *"an env file is a
place for plain values"*.

O que decidir:

- **Ambiente x tabela.** No ambiente, adicionar alguém é um redeploy. Numa tabela, é uma tela,
  mas uma tela que edita quem pode entrar é, em tudo menos no nome, gestão de usuários, e
  reabre a decisão de portão-na-borda que o mapa fechou.
- **Domínio inteiro é permitido?** Uma entrada como `@minhaempresa.com`, ou só e-mails literais?
  Curinga de domínio é conveniente e é também como se entra sem querer.
- **O que o usuário não-autorizado vê.** Página dizendo "sem acesso" com o e-mail que ele usou,
  ou 404 genérico? A primeira é humana, a segunda não confirma para um estranho que a instância
  existe.
- **Lista vazia significa o quê?** `cors_origins` tem precedente: uma lista vazia é lida como
  "nenhum acesso", deliberadamente, em vez de cair no default. Seguir o mesmo princípio (vazio =
  ninguém entra) ou o oposto (vazio = auth desligada, útil no compose)? O ticket 07 depende
  desta resposta.
- **Vocabulário.** Se a decisão introduzir termo que apareça no código, ele vai para o
  `CONTEXT.md`. A expectativa é que não introduza nenhum; se introduzir, é sinal de que o portão
  virou entidade.
