# USTC Code

[![Commit Activity](https://img.shields.io/github/commit-activity/w/ustc-code/ustc-code)](https://github.com/ustc-code/ustc-code/graphs/commit-activity)
[![Checks](https://img.shields.io/github/check-runs/ustc-code/ustc-code/main)](https://github.com/ustc-code/ustc-code/actions)
[![Version](https://img.shields.io/pypi/v/ustc-code)](https://pypi.org/project/ustc-code/)
[![Downloads](https://img.shields.io/pypi/dw/ustc-code)](https://pypistats.org/packages/ustc-code)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/ustc-code/ustc-code)

[USTC Code](https://www.ustc-code.com/code/) | [Documentation](./docs/en/index.md) | [文档](./docs/zh/index.md)

USTC Code is an AI agent that runs in the terminal, helping you complete software development tasks and terminal operations. It can read and edit code, execute shell commands, search and fetch web pages, and autonomously plan and adjust actions during execution.

## Getting Started

See [Getting Started](./docs/en/guides/getting-started.md) for how to install and start using USTC Code.

## Key Features

### Shell command mode

USTC Code is not only a coding agent, but also a shell. You can switch the shell command mode by pressing `Ctrl-X`. In this mode, you can directly run shell commands without leaving USTC Code.

![](./docs/media/shell-mode.gif)

> [!NOTE]
> Built-in shell commands like `cd` are not supported yet.

### MCP support

USTC Code supports MCP (Model Context Protocol) tools.

**`ustc-code mcp` sub-command group**

You can manage MCP servers with `ustc-code mcp` sub-command group. For example:

```sh
# Add streamable HTTP server:
ustc-code mcp add --transport http context7 https://mcp.context7.com/mcp --header "CONTEXT7_API_KEY: ctx7sk-your-key"

# Add streamable HTTP server with OAuth authorization:
ustc-code mcp add --transport http --auth oauth linear https://mcp.linear.app/mcp

# Add stdio server:
ustc-code mcp add --transport stdio chrome-devtools -- npx chrome-devtools-mcp@latest

# List added MCP servers:
ustc-code mcp list

# Remove an MCP server:
ustc-code mcp remove chrome-devtools

# Authorize an MCP server:
ustc-code mcp auth linear
```

**Ad-hoc MCP configuration**

USTC Code also supports ad-hoc MCP server configuration via CLI option.

Given an MCP config file in the well-known MCP config format like the following:

```json
{
  "mcpServers": {
    "context7": {
      "url": "https://mcp.context7.com/mcp",
      "headers": {
        "CONTEXT7_API_KEY": "YOUR_API_KEY"
      }
    },
    "chrome-devtools": {
      "command": "npx",
      "args": ["-y", "chrome-devtools-mcp@latest"]
    }
  }
}
```

Run `ustc-code` with `--mcp-config-file` option to connect to the specified MCP servers:

```sh
ustc-code --mcp-config-file /path/to/mcp.json
```

### More

See more features in the [Documentation](./docs/en/index.md).

## Development

To develop USTC Code, run:

```sh
git clone https://github.com/ustc-code/ustc-code.git
cd ustc-code

make prepare  # prepare the development environment
```

Then you can start working on USTC Code.

Refer to the following commands after you make changes:

```sh
uv run ustc-code  # run USTC Code

make format  # format code
make check  # run linting and type checking
make test  # run tests
make test-ustc-code  # run USTC Code tests only
make test-kosong  # run kosong tests only
make test-pykaos  # run pykaos tests only
make build  # build python packages
make build-bin  # build standalone binary
make help  # show all make targets
```
