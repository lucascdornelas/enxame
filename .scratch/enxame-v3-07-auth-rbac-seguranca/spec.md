# Especificação: Autenticação, RBAC e Gestão Segura de Segredos

Status: ready-for-agent

## Problem Statement

Atualmente, o Enxame não possui controle de acesso nem autenticação de usuários:
1. **Ambiente Totalmente Aberto**: Qualquer pessoa na rede que acesse a porta da interface web ou da API possui privilégios totais de administrador, podendo visualizar dados sensíveis de clientes, exportar segredos, criar e deletar agentes e gastar saldo de provedores de LLM.
2. **Ausência de Papéis de Usuário (RBAC)**: Em empresas reais, operadores de atendimento que usam o Inbox não devem poder alterar a arquitetura dos agentes, editar prompts ou visualizar tokens de webhook. Da mesma forma, auditores precisam de acesso somente-leitura.
3. **Persistência Insegura de Segredos**: Tokens de canais e chaves de ferramentas residem em colunas JSONB no PostgreSQL sem camada formal de criptografia de envelope (*envelope encryption*).

## Solution

Profissionalizar a camada de segurança com três pilares corporativos:
1. **Autenticação Unificada (AuthN)**:
   - Suporte a login seguro com e-mail/senha e provedores OAuth (Google e GitHub).
   - Sessões JWT seguras gerenciadas via NextAuth/Auth.js no frontend e validadas por chave pública/segredo compartilhado no backend FastAPI.
   - Retrocompatibilidade: em instalações locais e de desenvolvimento sem variáveis de autenticação configuradas (`AUTH_DISABLED=true`), a plataforma continua operando no modo sem login como usuário administrador automático.
2. **Controle de Acesso Baseado em Papéis (RBAC - AuthZ)**:
   - Associação de usuários a Workspaces através da tabela `workspace_memberships` com papéis estritos:
     - `admin`: controle total do Workspace (membros, faturamento, canais, exclusão de entidades).
     - `builder`: cria e gerencia agentes, ferramentas, gatilhos e bases de conhecimento.
     - `operator`: atende no Inbox (`/threads`), inspeciona conversas, envia feedback nas runs e gerencia memórias de contatos (`/contacts`). Não altera topologia nem visualiza chaves de API.
     - `viewer`: visualiza dashboards, topologia e relatórios em modo somente-leitura.
   - Enforce de permissões no backend através de dependências FastAPI (`RequireRole("admin")`, etc.) e ocultação seletiva de botões/ações no frontend.
3. **Criptografia de Envelope para Segredos**:
   - Módulo criptográfico central `enxame.security.crypto`:
     - Utiliza AES-256-GCM com chave mestra derivada de variável de ambiente (`ENCRYPTION_MASTER_KEY`) ou KMS externo.
     - Criptografa dados sensíveis de canais e ferramentas no momento do salvamento no banco e descriptografa apenas em memória durante a execução do worker.

## User Stories

1. Como proprietário de uma empresa, quero que o acesso ao painel do Enxame exija login com e-mail/senha ou Google SSO, para que pessoas não autorizadas não acessem os dados operacionais da empresa.
2. Como administrador, quero convidar novos membros para o meu Workspace informando e-mail e atribuindo um papel (`builder`, `operator`, `viewer`), para delegar responsabilidades na equipe.
3. Como operador de atendimento, quero fazer login e ver apenas o Inbox de conversas e memórias de contatos, sem permissão para deletar agentes ou alterar regras de ferramentas.
4. Como desenvolvedor/builder, quero ter acesso à criação de agentes e ferramentas, mas sem permissão para adicionar ou remover outros membros administradores do Workspace.
5. Como auditor de segurança, quero que tokens do WhatsApp e senhas de servidores MCP sejam armazenados criptografados com AES-256 no banco de dados, para que um dump vazado do banco não exponha credenciais de produção.
6. Como desenvolvedor rodando o Enxame localmente em máquina de testes, quero poder rodar a aplicação com `AUTH_DISABLED=true` sem precisar configurar OAuth ou preencher login a cada teste.

## Implementation Decisions

- **Tabelas de Autenticação e Associação**:
  - `users`: `id` (UUID), `email` (único), `hashed_password` (nullable para OAuth), `name`, `avatar_url`, `created_at`.
  - `workspace_memberships`: `id`, `user_id` (FK cascade), `workspace_id` (FK cascade), `role` (`admin`, `builder`, `operator`, `viewer`), com restrição única em `(user_id, workspace_id)`.
- **Validação de Token na API**:
  - Dependência `CurrentMemberDep`: extrai o JWT do cabeçalho `Authorization: Bearer <token>`, valida o usuário, consulta a associação com o `workspace_id` ativo e injeta o objeto de membro com suas permissões.
  - Se `AUTH_DISABLED=true`, injeta automaticamente um membro `admin` mockado para manter 100% de compatibilidade com os testes de integração existentes.
- **Criptografia de Credenciais**:
  - Campo `credentials_encrypted` em `channels` e `tools`: salva payload serializado com nonce e tag de autenticação AES-GCM em base64.

## Testing Decisions

- **O que faz um bom teste**: Validar que usuários sem privilégios recebam status HTTP 403 ao tentar deletar agentes ou exportar blueprints, que operadores consigam interagir com threads normalmente e que dados criptografados no banco não sejam legíveis em texto plano.
- **Módulos Testados**:
  - Dependência de RBAC: testes unitários com cada papel tentando acessar rotas administrativas.
  - Módulo Criptográfico: teste de cifragem e decifragem garantindo integridade e integridade falha quando a chave ou tag é adulterada.
  - Endpoints de Membros: criação de convites, alteração de papéis e remoção de membros.
- **Prior Art**:
  - Testes de dependências FastAPI em `apps/api/tests/unit/test_api_app.py`.

## Out of Scope

- Autenticação por biometria / WebAuthn / Passkeys.
- Federação de identidades corporativas SCIM (provisionamento automático de contas via Okta/Azure AD).

## Further Notes

O isolamento com RBAC viabiliza a venda do Enxame no modelo SaaS B2B, permitindo que uma única empresa tenha múltiplos operadores atendendo sem risco de alteração indevida da infraestrutura de IA.
