# 02: Validação e Importação Atômica de Blueprints com Assistente de Variáveis

**What to build:** Permitir que desenvolvedores e operadores importem arquivos YAML de Blueprint para provisionar automaticamente uma topologia funcional de agentes, ferramentas e gatilhos no Workspace ativo, com validação estrita de dependências e formulário assistido para preenchimento de variáveis requeridas.

**Blocked by:** 01: Schema Declarativo e Exportação de Blueprints do Workspace (YAML)

**Status:** completed

- [x] Validador estrito de integridade referencial: detecta referências inexistentes entre ferramentas e agentes, ciclos de delegação ilegais e variáveis obrigatórias não declaradas antes de aplicar alterações no banco.
- [x] Motor de importação atômico: criação de ferramentas, bases de conhecimento, agentes, subagentes e gatilhos em uma única transação no banco de dados vinculadas ao `workspace_id` ativo (rollback completo caso ocorra qualquer falha).
- [x] Endpoint de API `POST /api/v1/workspaces/import-blueprint` recebendo o documento YAML (ou parâmetro alternativo `template_slug`) e o mapa de valores preenchidos para as variáveis (`variable_values`).
- [x] Modal/Assistente de importação na interface web: suporta upload manual de arquivo YAML ou abertura com blueprint pré-carregado (acionado pela Galeria de Templates), renderização dinâmica de campos de formulário para as variáveis detectadas e confirmação de provisionamento com feedback de sucesso ou erros de validação.
- [x] Testes de integração validando a criação correta de todas as entidades relacionadas e a transacionalidade atômica com rollback diante de blueprints inválidos.
