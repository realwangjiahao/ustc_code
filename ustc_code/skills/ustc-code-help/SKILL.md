---
name: ustc-code-help
description: Answer USTC Code usage, configuration, and troubleshooting questions. Use when user asks about USTC Code installation, setup, configuration, slash commands, keyboard shortcuts, MCP integration, providers, environment variables, how something works internally, or any questions about USTC Code itself.
---

# USTC Code Help

Help users with USTC Code questions by consulting documentation and source code.

## Strategy

1. **Prefer official documentation** for most questions
2. **Read local source** when in the USTC Code project itself, or when user is developing with USTC Code as a library (e.g., importing from `ustc_code` in their code)
3. **Clone and explore source** for complex internals not covered in docs - **ask user for confirmation first**

## Documentation

Base URL: local `docs/`

Fetch documentation index to find relevant pages:

```
docs/llms.txt
```

### Page URL Pattern

- English: `docs/en/...`
- Chinese: `docs/zh/...`

### Topic Mapping

| Topic | Page |
|-------|------|
| Installation, first run | `/en/guides/getting-started.md` |
| Config files | `/en/configuration/config-files.md` |
| Providers, models | `/en/configuration/providers.md` |
| Environment variables | `/en/configuration/env-vars.md` |
| Slash commands | `/en/reference/slash-commands.md` |
| CLI flags | `/en/reference/ustc-code-command.md` |
| Keyboard shortcuts | `/en/reference/keyboard.md` |
| MCP | `/en/customization/mcp.md` |
| Agents | `/en/customization/agents.md` |
| Skills | `/en/customization/skills.md` |
| FAQ | `/en/faq.md` |

## Source Code

Repository: this local fork

When to read source:

- In USTC Code project directory (check `pyproject.toml` for `name = "ustc-code"`)
- User is importing `ustc_code` as a library in their project
- Question about internals not covered in docs (ask user before cloning)
