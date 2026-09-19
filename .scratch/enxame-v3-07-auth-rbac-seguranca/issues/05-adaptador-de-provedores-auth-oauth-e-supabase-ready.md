# 05: Adaptador de Provedores de Autenticação (OAuth e Supabase-Ready)

**What to build:** Permitir login social e federado com 1 clique através de contas Google e GitHub, utilizando uma camada de adaptadores de autenticação plugável no frontend e na API. O design do adaptador isola o provedor de identidade, permitindo operar localmente no Home Server via OAuth 2.0 padrão e fornecendo uma ponte direta de configuração para conectar a provedores gerenciados como Supabase Auth ou Firebase/GCP Identity Platform sem refatorar as regras de negócio do Enxame.

**Blocked by:** 02: Autenticação JWT Desacoplada e Modelo de Usuários/Membros, 04: Gestão de Membros do Workspace e UI Adaptativa por Papel

**Status:** ready-for-agent

- [ ] Arquitetura de adaptador de autenticação no frontend web (`AuthAdapter`):
  - Suporte a múltiplos provedores configuráveis via variáveis de ambiente (`AUTH_PROVIDER="local" | "supabase" | "firebase"`).
  - Configuração de botões "Entrar com Google" e "Entrar com GitHub" na tela de login.
- [ ] Endpoints ou callbacks de autenticação social:
  - Recepção e validação do token do provedor externo.
  - Criação automática (JIT provisioning) da conta do usuário na tabela `users` caso seja o primeiro acesso, associando avatar e nome obtidos do provedor.
  - Associação automática do novo usuário ao workspace padrão ou ao workspace indicado no convite.
- [ ] Documentação e variáveis de ambiente documentadas no `.env.example` cobrindo:
  - Modo local / Home Server (OAuth direto com Google/GitHub Client ID).
  - Modo Nuvem / Supabase (instruções de configuração com `NEXT_PUBLIC_SUPABASE_URL`, `SUPABASE_ANON_KEY` e `SUPABASE_JWT_SECRET`).
- [ ] Testes automatizados cobrindo a troca de código OAuth por sessão autenticada, o provisionamento de novos usuários e a validação de interoperabilidade dos tokens.
