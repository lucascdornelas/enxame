# 19: Imagem e pipeline de build

**Type:** task
**Status:** open
**Blocked by:** 15

## Question

Como o código vira imagem, e como a imagem vira revisão em produção?

Bloqueado pelo 15 porque a lista de artefatos depende do desenho final: `api` mais worker mais
BFF, ou `api` mais worker mais um bundle estático.

O que precisa ficar resolvido:

- **Registro**: Artifact Registry, região, e política de retenção (imagem velha acumula e custa).
- **Quem builda**: Cloud Build ou GitHub Actions, e como autentica na GCP.
- **`.dockerignore`.** O diretório `.venv` do `apps/api` e o `.next` do `apps/web` existem no
  disco e estão no `.gitignore`, mas `.gitignore` não é `.dockerignore`: um `COPY .` que leve o
  `.venv` junto produz imagem enorme com binários da máquina de quem buildou. Conferir os
  Dockerfiles atuais.
- **Tamanho da imagem contra cold start.** O ticket 01 traz o número; imagem menor sobe mais
  rápido, e o cold start é sentido pelo usuário num deploy que escala a zero.
- **Deploy do bundle estático** para o Hosting, no mesmo pipeline.
- **Ordem em relação à migration** (ticket 13).

Tipo `task`: não há decisão de arquitetura aqui, há trabalho que precisa estar feito para que
qualquer coisa chegue à nuvem.
