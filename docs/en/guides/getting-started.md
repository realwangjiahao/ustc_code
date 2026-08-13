# Getting Started

## What is USTC Code

USTC Code is an AI agent that runs in the terminal, helping you complete software development tasks and terminal operations. It can read and edit code, execute shell commands, search and fetch web pages, and autonomously plan and adjust actions during execution.

USTC Code is suited for:

- **Writing and modifying code**: Implementing new features, fixing bugs, refactoring code
- **Understanding projects**: Exploring unfamiliar codebases, answering architecture and implementation questions
- **Automating tasks**: Batch processing files, running builds and tests, executing scripts

USTC Code supports the following usage modes:

- **[Interactive CLI (`ustc-code`)](../reference/ustc-code-command.md)**: Chat with AI in the terminal using natural language or execute shell commands directly

::: info Tip
If you encounter issues or have suggestions, please provide feedback on [GitHub Issues](https://github.com/ustc-code/ustc-code/issues).
:::

## Installation

Install [uv](https://docs.astral.sh/uv/) first, then install USTC Code via uv:

```sh
# Linux / macOS
uv tool install --python 3.13 ustc-code
```

```powershell
# Windows (PowerShell)
uv tool install --python 3.13 ustc-code
```

Verify the installation:

```sh
ustc-code --version
```

::: tip
Due to macOS security checks, the first run of the `ustc-code` command may take longer. You can add your terminal application in "System Settings → Privacy & Security → Developer Tools" to speed up subsequent launches.
:::

To upgrade an existing install:

```sh
uv tool upgrade ustc-code --no-cache
```

::: tip
USTC Code supports Python 3.12–3.14, with Python 3.13 recommended.
:::

## Upgrade and uninstall

Upgrade to the latest version:

```sh
uv tool upgrade ustc-code --no-cache
```

Uninstall USTC Code:

```sh
uv tool uninstall ustc-code
```

## First run

Run the `ustc-code` command in the project directory where you want to work to start USTC Code:

```sh
cd your-project
ustc-code
```

On first launch, you need to configure your API source. Enter the `/login` command to start configuration:

```
/login
```

After execution, first select a platform. We recommend **USTC Code**, which automatically opens a browser for OAuth authorization; selecting other platforms requires entering an API key. After configuration, USTC Code will automatically save the settings and reload. See [Providers](../configuration/providers.md) for details.

Now you can chat with USTC Code directly using natural language. Try describing a task you want to complete, for example:

```
Show me the directory structure of this project
```

::: tip
If the project doesn't have an `AGENTS.md` file, you can run the `/init` command to have USTC Code analyze the project and generate this file, helping the AI better understand the project structure and conventions.
:::

Enter `/help` to view all available [slash commands](../reference/slash-commands.md) and usage tips.
