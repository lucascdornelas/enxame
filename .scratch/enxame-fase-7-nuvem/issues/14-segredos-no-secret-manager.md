# 14: Segredos no Secret Manager

**Type:** grilling
**Status:** open
**Blocked by:** 01

## Question

O `.env` vira o quê na nuvem?

Hoje o `.env` carrega chaves de provedor de LLM, a URL do banco, a URL do Redis, as chaves do
Langfuse, e um número aberto de variáveis com prefixo `TOOL_SECRET_` — segredos que ferramentas
HTTP cadastradas pela interface referenciam por nome.

O que decidir:

- **Secret Manager montado como variável de ambiente x lido pelo SDK.** Montado como env var, o
  `config.py` não muda uma linha: pydantic-settings continua lendo do ambiente. É quase certo o
  caminho certo; confirmar preço e limite de tamanho no ticket 01.
- **O prefixo `TOOL_SECRET_` é o caso difícil.** É um conjunto **aberto**: cada ferramenta nova
  pode exigir um segredo novo, e `config.py` os lê direto de `os.environ`. Com montagem por env
  var, adicionar uma ferramenta com segredo novo vira um redeploy. Aceitável, ou esse conjunto
  precisa de leitura dinâmica?
- **O prefixo é fronteira de segurança, não convenção.** O método recusa qualquer nome sem o
  prefixo, e o docstring diz por quê: sem isso, uma ferramenta cadastrada poderia referenciar a
  chave da Anthropic e exfiltrá-la. Qualquer desenho novo mantém essa recusa.
- **Quem tem acesso a quê.** O `web` hoje recebe **uma** variável de propósito: o
  `docker-compose.yml` explica que passar o `.env` inteiro para um processo que nunca chama
  provedor põe as credenciais do deploy no ambiente de um segundo contêiner, e no ambiente sob o
  qual uma página renderiza. Service accounts separadas por serviço preservam isso; uma
  compartilhada joga fora.
- **A chave de assinatura de sessão** (ticket 05) e o segredo do OAuth entram nesse mesmo lugar.
