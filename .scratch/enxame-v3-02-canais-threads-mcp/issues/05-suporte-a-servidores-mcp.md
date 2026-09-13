# 05: Suporte a Servidores MCP (Model Context Protocol) como Ferramentas

**What to build:** Integrar o Model Context Protocol (MCP) ao catálogo de ferramentas do Enxame, permitindo que agentes descubram e executem dinamicamente ferramentas expostas por servidores MCP remotos (via transporte SSE) com isolamento estrito por Workspace.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Novo tipo de ferramenta `kind: mcp` na entidade `tools` com configuração contendo `server_url`, `transport` (`sse`), `auth_header` e lista de `enabled_tools`.
- [ ] Cliente MCP assíncrono no backend capaz de executar handshake SSE (`/sse`), listar ferramentas remotas (`tools/list`) e despachar chamadas (`tools/call`).
- [ ] Conversão dinâmica de esquemas JSONSchema retornados pelo MCP para ferramentas compatíveis com LangGraph e validação Pydantic.
- [ ] Aplicação de proteção de rede contra SSRF e DNS rebinding reutilizando o `net_guard` do Enxame nas conexões com servidores MCP.
- [ ] Testes unitários com mock de servidor MCP SSE cobrindo descoberta de ferramentas, execução de chamadas com parâmetros estruturados e tratamento de falhas.
