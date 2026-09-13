# 07: CA1 x OAuth no compose local

**Type:** grilling
**Status:** open
**Blocked by:** 05, 06

## Question

O critério de aceite CA1 exige que copiar o `.env.example`, preencher a chave e rodar
`docker compose up` subam a plataforma **sem passo manual adicional**. Google OAuth exige criar
um projeto e um client ID no console da Google. Os dois não podem ser verdade ao mesmo tempo.

As saídas, e é preciso escolher uma:

- **Auth desligada por padrão no compose**, ligada por configuração. CA1 sobrevive intacto, o
  ambiente de dev fica igual ao de hoje, e o caminho autenticado passa a ser um caminho que
  quase nunca roda localmente, que é como um bug de auth chega em produção sem ninguém ver.
- **Auth sempre ligada, com provedor falso no compose.** Um login local que aceita um e-mail da
  whitelist sem ir à Google. CA1 sobrevive, o caminho autenticado roda sempre, ao custo de um
  segundo provedor de identidade que existe só para dev e que é uma porta se algum dia subir em
  produção por engano.
- **Emendar o CA1.** Assumir que autenticar é passo manual legítimo e reescrever o critério.
  Honesto, e custa o critério de aceite mais simples que o projeto tem.

Decidir também: se auth pode ser desligada, **como o código impede que ela seja desligada em
produção**. A configuração que faz isso é a mais perigosa do repositório.

Consultar: spec §1.4 (CA1), `Makefile` (alvo `test-integration`), `.env.example`.
