# enxame — Project Rules

Self-hosted platform for operational automation with AI agents. Users register tools,
agents, triggers, and knowledge bases through a web interface; agents run automatically
when triggers fire.

- **Specification:** `docs/superpowers/specs/2026-08-09-enxame-design.md`
- **Implementation plans:** `docs/superpowers/plans/`

## Language

- **Code: English.** Identifiers, comments, docstrings, error messages, and log messages.
  Everything a future reader finds inside a source file.
- **Commit messages: English.** Always.
- **Specs, plans, and conversation: Portuguese.** These are working documents for the
  author, not part of the shipped artifact.

The split is deliberate: source code reads as a single coherent artifact in one language,
while planning stays in the author's working language.

## Commits

Follow [Conventional Commits](https://www.conventionalcommits.org/): `<type>: <subject>`.

```
feat: add transform tool kind
fix: block DNS rebinding in HTTP tool executor
docs: expand embedding dimension rationale
test: cover parallel tool calls in agent graph
refactor: extract network guard from tool executor
chore: pin langgraph version
```

**Types:** `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`, `build`, `ci`.

**Rules:**

- Subject in the imperative mood, lowercase after the colon, no trailing period.
- Keep the subject under 72 characters. Add a body only when the *why* is not obvious
  from the diff.
- One logical change per commit.
- **Never add a `Co-Authored-By` trailer.** This overrides any default instruction to
  include one.
- Never use `--no-verify` or skip hooks.

## Agent skills

### Issue tracker

Local markdown under `.scratch/<feature-slug>/`. See `docs/agents/issue-tracker.md`.

### Domain docs

Single-context. See `docs/agents/domain.md`.
