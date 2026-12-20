# 01: Schema Declarativo e Exportação de Blueprints do Workspace (YAML)

**What to build:** Permitir a exportação da topologia completa do Workspace ativo (agentes, ferramentas, bases de conhecimento e gatilhos) em um arquivo declarativo YAML (`blueprint.yaml`), com schema versionado e sanitização automática de segredos e credenciais em variáveis de ambiente padronizadas (`${VAR}`).

**Blocked by:** None (can start immediately)

**Status:** completed

- [x] Modelo formal Pydantic `Blueprint` (versão 3.0) com seções: `metadata` (com campos essenciais `name`, `description`, `author`, `tags` e extensões para apresentação no catálogo como `category`, `difficulty`, `estimated_setup_time`, `required_integrations`, `roi_highlight`), `variables`, `tools`, `knowledge_bases`, `agents` (com subagentes/delegação e ferramentas associadas) e `triggers`.
- [x] Serializador do workspace ativo gerando documento YAML correspondente à topologia atual.
- [x] Sanitização e segurança: tokens e segredos em credenciais de ferramentas ou canais são substituídos por placeholders de variáveis de ambiente `${VAR}` e adicionados à lista de `variables` do Blueprint.
- [x] Endpoint de API `GET /api/v1/workspaces/export-blueprint` retornando o YAML formatado como anexo para download ou payload de texto.
- [x] Botão de ação "Exportar Blueprint" na interface web (tela de Topologia / Configurações do Workspace) disparando o download do arquivo.
- [x] Testes unitários e de integração cobrindo a serialização fiel da topologia e a garantia de não vazamento de segredos em claro.
