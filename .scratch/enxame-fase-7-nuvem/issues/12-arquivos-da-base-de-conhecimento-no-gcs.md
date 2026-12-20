# 12: Arquivos da base de conhecimento no GCS

**Type:** grilling
**Status:** open
**Blocked by:** 01

## Question

O volume `kb_files` não existe no Cloud Run. Onde ficam os arquivos enviados?

O problema mais fácil do mapa, e por bom motivo: `adapters/local_storage.py` já é implementação
de um **port**, e o docstring diz em voz alta *"Swapping this for S3 or MinIO is another
implementation of the same port, not a refactor — which is the reason the port exists (§3.1)."*
A decisão é qual implementação, não se cabe.

O que decidir:

- **Bucket GCS x volume GCS montado no Cloud Run.** O volume montado deixa o código igual; o
  bucket via SDK é o caminho normal e testável. Preço e latência dos dois no ticket 01.
- **As três garantias do `LocalStorage` que a implementação nova tem que manter**, e nenhuma é
  cosmética: (1) o nome armazenado é **gerado** (UUID), nunca o nome enviado pelo browser, porque
  um caminho relativo com `..` é string legal num multipart; (2) leitura e remoção **confinam à
  raiz** mesmo para caminhos que a própria classe emitiu, porque o valor faz ida-e-volta por uma
  coluna de banco, e coluna é lugar onde gente escreve; (3) I/O fora do event loop, já que uma
  escrita de 20 MiB no loop trava todas as outras requisições do processo.
- **Quem escreve e quem lê.** O compose monta `kb_files` no `api` **e** no `worker` de propósito:
  um escreve o arquivo, o outro lê. `config.py` avisa que dois volumes separados deixariam todo
  documento falhando com arquivo ausente, num deploy que por fora parece correto. O desenho novo
  precisa da mesma propriedade, e ela precisa ser difícil de errar.
- **Permissão.** Qual service account, com qual papel, e o bucket privado (deve ser).

## Context (do ticket 01, resolvido em 2026-09-07)

O upload de 20 MiB cabe: o limite de request do Cloud Run é 32 MiB em HTTP/1 e não há limite em
HTTP/2. Era um item da névoa do mapa e está fechado — `document_max_bytes` não precisa mudar por
causa da nuvem.

Atenção ao caminho, porém: se o upload passar por um rewrite do Firebase Hosting (ticket 15), o
corte de 60 segundos do Hosting vale para ele também. Um upload de 20 MiB numa conexão ruim pode
não caber em 60s.
