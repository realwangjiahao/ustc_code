# USTC Code CLI

## Quick commands (use uv)

- `make prepare` (sync deps for all workspace packages and install git hooks)
- `make format`
- `make check`
- `make test`
- `make ai-test`
- `make build` / `make build-bin`

If running tools directly, use `uv run ...`.

## Project overview

USTC Code CLI is a Python command-line agent for software engineering workflows. It supports an
interactive shell, one-shot prompts, and MCP tool loading.

## Tech stack

- Python 3.12+ (tooling configured for 3.14)
- CLI framework: Typer
- Async runtime: asyncio
- LLM framework: kosong
- MCP integration: fastmcp
- Logging: loguru
- Package management/build: uv + uv_build; PyInstaller for binaries
- Tests: pytest + pytest-asyncio; lint/format: ruff; types: pyright + ty

## Architecture overview

- **CLI entry**: `ustc_code/cli.py` (Typer) parses flags (agent spec, config, MCP)
  and routes into `UstcCodeCLI` in `ustc_code/app.py`.
- **App/runtime setup**: `UstcCodeCLI.create` loads config (`ustc_code/config.py`), chooses a
  model/provider (`ustc_code/llm.py`), builds a `Runtime` (`ustc_code/soul/agent.py`),
  loads an agent spec, restores `Context`, then constructs `UstcCodeSoul`.
- **Agent specs**: YAML under `ustc_code/agents/` loaded by `ustc_code/agentspec.py`.
  Specs can `extend` base agents, select tools by import path, and define fixed subagents.
  System prompts live alongside specs; builtin args include `USTC_CODE_NOW`, `USTC_CODE_WORK_DIR`,
  `USTC_CODE_WORK_DIR_LS`, `USTC_CODE_AGENTS_MD`, `USTC_CODE_SKILLS` (this file is injected via
  `USTC_CODE_AGENTS_MD`).
- **Tooling**: `ustc_code/soul/toolset.py` loads tools by import path, injects dependencies,
  and runs tool calls. Built-in tools live in `ustc_code/tools/` (shell, file, code, web, todo,
  multiagent, dmail, think). `ustc_code/tools/code/` provides Python AST entity operations and
  keeps file/text tools available as fallbacks. MCP tools are loaded via `fastmcp`; CLI management is in
  `ustc_code/mcp.py` and stored in the share dir.
- **Subagents**: `LaborMarket` in `ustc_code/soul/agent.py` manages fixed and dynamic
  subagents. The Task tool (`ustc_code/tools/multiagent/`) spawns them.
- **Core loop**: `ustc_code/soul/ustc_soul.py` is the main agent loop. It accepts user input,
  handles slash commands (`ustc_code/soul/slash.py`), appends to `Context`
  (`ustc_code/soul/context.py`), calls the LLM (kosong), runs tools, and performs compaction
  (`ustc_code/soul/compaction.py`) when needed.
- **Approvals**: `ustc_code/soul/approval.py` mediates user approvals for tool actions; the
  soul forwards approval requests over `Wire` for UI handling.
- **Shell/Wire**: `ustc_code/soul/run_soul` connects `UstcCodeSoul` to an internal `Wire`
  (`ustc_code/wire/`) so the CLI shell can stream events.
- **Shell UI**: `ustc_code/ui/shell/` handles interactive TUI input, shell command mode,
  and slash command autocomplete; it is the default interactive experience.
- **Slash commands**: Soul-level commands live in `ustc_code/soul/slash.py`; shell-level
  commands live in `ustc_code/ui/shell/slash.py`. The shell UI exposes both and dispatches
  based on the registry. Standard skills register `/skill:<skill-name>` and load `SKILL.md`
  as a user prompt; flow skills register `/flow:<skill-name>` and execute the embedded flow.

## Major modules and interfaces

- `ustc_code/app.py`: `UstcCodeCLI.create(...)` and `UstcCodeCLI.run(...)` are the main programmatic
  entrypoints; this is what UI layers use.
- `ustc_code/soul/agent.py`: `Runtime` (config, session, builtins), `Agent` (system prompt +
  toolset), and `LaborMarket` (subagent registry).
- `ustc_code/soul/ustc_soul.py`: `UstcCodeSoul.run(...)` is the loop boundary; it emits Wire
  messages and executes tools via `UstcCodeToolset`.
- `ustc_code/soul/context.py`: conversation history + checkpoints; used by DMail for
  checkpointed replies.
- `ustc_code/soul/toolset.py`: load tools, run tool calls, bridge to MCP tools.
- `ustc_code/ui/shell/*`: the CLI shell frontend; it consumes `Wire` messages.
- `ustc_code/wire/*`: internal event types and transport used by the shell and agent loop.

## Repo map

- `ustc_code/agents/`: built-in agent YAML specs and prompts
- `ustc_code/prompts/`: shared prompt templates
- `ustc_code/soul/`: core runtime/loop, context, compaction, approvals
- `ustc_code/tools/`: built-in tools
- `ustc_code/ui/shell/`: interactive CLI shell
- `packages/kosong/`, `packages/kaos/`: workspace deps
  + Kosong is an LLM abstraction layer designed for modern AI agent applications.
    It unifies message structures, asynchronous tool orchestration, and pluggable
    chat providers so you can build agents with ease and avoid vendor lock-in.
  + PyKAOS is a lightweight Python library providing an abstraction layer for agents
    to interact with operating systems. File operations and command executions via KAOS
    can be easily switched between local environment and remote systems over SSH.
- `tests/`, `tests_ai/`: test suites

## Conventions and quality

- Python >=3.12 (ty config uses 3.14); line length 100.
- Ruff handles lint + format (rules: E, F, UP, B, SIM, I); pyright + ty for type checks.
- Tests use pytest + pytest-asyncio; files are `tests/test_*.py`.
- CLI entry points: `ustc-code` / `ustc_code` -> `ustc_code/cli.py`.
- User config: `~/.ustc_code/config.toml`; logs, sessions, and MCP config live in `~/.ustc_code/`.

## Git commit messages

Conventional Commits format:

```
<type>(<scope>): <subject>
```

Allowed types:
`feat`, `fix`, `test`, `refactor`, `chore`, `style`, `docs`, `perf`, `build`, `ci`, `revert`.

## Versioning

The project follows a **minor-bump-only** versioning scheme (`MAJOR.MINOR.PATCH`):

- **Patch** version is always `0`. Never bump it.
- **Minor** version is bumped for any change: new features, improvements, bug fixes, etc.
- **Major** version is only changed by explicit manual decision; it stays unchanged during
  normal development.

Examples: `0.68.0` → `0.69.0` → `0.70.0`; never `0.68.1`.

This rule applies to all packages in the repo (root and `packages/*`) as well as release
and skill workflows.

## Release workflow

1. Ensure `main` is up to date (pull latest).
2. Create a release branch, e.g. `bump-0.68` or `bump-pykaos-0.5.3`.
3. Update `CHANGELOG.md`: rename `[Unreleased]` to `[0.68] - YYYY-MM-DD`.
4. Update `pyproject.toml` version.
5. Run `uv sync` to align `uv.lock`.
6. Commit the branch and open a PR.
7. Merge the PR, then switch back to `main` and pull latest.
8. Tag and push:
   - `git tag 0.68` or `git tag pykaos-0.5.3`
   - `git push --tags`
9. GitHub Actions handles the release after tags are pushed.
