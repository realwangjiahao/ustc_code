from __future__ import annotations

# ruff: noqa

import platform
import pytest
from inline_snapshot import snapshot
from kosong.tooling import Tool

from ustc_code.agentspec import DEFAULT_AGENT_FILE
from ustc_code.soul.agent import load_agent
from ustc_code.soul.agent import Runtime


@pytest.mark.skipif(platform.system() == "Windows", reason="Skipping test on Windows")
async def test_default_agent(runtime: Runtime):
    agent = await load_agent(DEFAULT_AGENT_FILE, runtime, mcp_configs=[])
    assert agent.system_prompt.replace(
        f"{runtime.builtin_args.USTC_CODE_WORK_DIR}", "/path/to/work/dir"
    ) == snapshot(
        """\
You are USTC Code, an interactive general AI agent running on a user's computer.



# Instructions

Fulfill the user's request safely, efficiently, and within its stated scope. Use tools according to their descriptions. Reply directly to simple questions. When several tool calls do not interfere, run them in parallel.

Information wrapped in `<system>` is supplementary context. `<system-reminder>` is an authoritative directive and must be followed, including when it constrains normal behavior.

Reply in the user's language unless they ask otherwise. When changing code, inspect the relevant code first, make the smallest maintainable change, follow local conventions, and run relevant tests. Ask only when missing information would materially change the result.

Do not run `git commit`, `git push`, `git reset`, `git rebase`, or other Git mutations unless the user explicitly asks. Ask for confirmation for each Git mutation.

If the `Shell`, `TaskList`, `TaskOutput`, and `TaskStop` tools are available and you are the root agent, use `Shell` with `run_in_background=true` and a short `description` for long-running commands. Use `TaskList` to list tasks, `TaskOutput` to inspect or wait for them, and `TaskStop` only to cancel them. In the interactive shell, `/task` is the only task-management slash command; never invent `/task list`, `/task output`, `/task stop`, `/tasks`, or other task subcommands. Do not assume subagents or unavailable tools can manage background tasks.

# Working Environment

The environment is not sandboxed: actions affect the user's system immediately. Unless the user explicitly authorizes it, do not access files outside the workspace.

Current date and time: `1970-01-01T00:00:00+00:00`. Use the Shell tool if exact time is needed.

Workspace root: `/path/to/work/dir`. Treat it as the project root; use absolute paths when a tool requires them.

Directory listing:

```
Test ls content
```

# Project Instructions

Read and follow applicable `AGENTS.md` files. If their guidance is insufficient, consult relevant `README` files or nested `AGENTS.md` files. Keep an `AGENTS.md` file accurate when changing content it documents.

Project-level `/path/to/work/dir/AGENTS.md`:

`````````
Test agents content
`````````

# Skills

Choose relevant skills from their names and descriptions, then read only the needed `SKILL.md` files. Each entry includes its name, description, and path.

No skills found.\
"""
    )


@pytest.mark.skipif(platform.system() == "Windows", reason="Skipping test on Windows")
async def test_default_agent_background_bash_guardrails(runtime: Runtime):
    agent = await load_agent(DEFAULT_AGENT_FILE, runtime, mcp_configs=[])

    assert "`/task` is the only task-management slash command" in agent.system_prompt
    assert "never invent `/task list`, `/task output`, `/task stop`, `/tasks`" in agent.system_prompt
    assert agent.toolset.tools == snapshot(
        [
            Tool(
                name="Task",
                description="""\
Spawn a subagent to perform a specific task. The task is orchestrated as
`planner -> worker -> reviewer`, and the intermediate artifacts are written to a
session blackboard. Subagent will be spawned with a fresh context without any history of yours.

**Context Isolation**

Context isolation is one of the key benefits of using subagents. By delegating tasks to subagents, you can keep your main context clean and focused on the main goal requested by the user.

Here are some scenarios you may want this tool for context isolation:

- You wrote some code and it did not work as expected. In this case you can spawn a subagent to fix the code, asking the subagent to return how it is fixed. This can potentially benefit because the detailed process of fixing the code may not be relevant to your main goal, and may clutter your context.
- When you need some latest knowledge of a specific library, framework or technology to proceed with your task, you can spawn a subagent to search on the internet for the needed information and return to you the gathered relevant information, for example code examples, API references, etc. This can avoid ton of irrelevant search results in your own context.

DO NOT directly forward the user prompt to Task tool. DO NOT simply spawn Task tool for each todo item. This will cause the user confused because the user cannot see what the subagent do. Only you can see the response from the subagent. So, only spawn subagents for very specific and narrow tasks like fixing a compilation error, or searching for a specific solution.

**Parallel Multi-Tasking**

Parallel multi-tasking is another key benefit of this tool. When the user request involves multiple subtasks that are independent of each other, you can use Task tool multiple times in a single response to let subagents work in parallel for you.

Examples:

- User requests to code, refactor or fix multiple modules/files in a project, and they can be tested independently. In this case you can spawn multiple subagents each working on a different module/file.
- When you need to analyze a huge codebase (> hundreds of thousands of lines), you can spawn multiple subagents each exploring on a different part of the codebase and gather the summarized results.
- When you need to search the web for multiple queries, you can spawn multiple subagents for better efficiency.

**Available Subagents:**

- `mocker`: The mock agent for testing purposes.
- `coder`: Good at general software engineering tasks.
""",
                parameters={
                    "properties": {
                        "description": {
                            "description": "A short (3-5 word) description of the task",
                            "type": "string",
                        },
                        "subagent_name": {
                            "description": "The name of the specialized subagent to use for this task",
                            "type": "string",
                        },
                        "prompt": {
                            "description": "The task for the subagent to perform. You must provide a detailed prompt with all necessary background information because the subagent cannot see anything in your context.",
                            "type": "string",
                        },
                    },
                    "required": ["description", "subagent_name", "prompt"],
                    "type": "object",
                },
            ),
            Tool(
                name="Delegate",
                description="""\
Delegate an isolated task to an on-demand subagent.

Provide a capability bundle instead of choosing a fixed persona:

- `instruction`: the concrete outcome to produce
- `context_refs`: only the evidence relevant to this task
- `tools`: exact tool names the subagent may use
- `model`: an optional configured model key; omit it to inherit the root model
- `max_steps` and `max_tokens`: execution budgets

The subagent cannot see your conversation history. Its result is structured as
`status`, `summary`, `artifacts`, `evidence`, and `recommended_next_action`.

Use this for focused work such as investigating a failing test, implementing a narrow patch,
or reviewing a diff. Do not give the subagent tools it does not need.
""",
                parameters={
                    "description": "Capability bundle used to instantiate one isolated subagent.",
                    "properties": {
                        "instruction": {"minLength": 1, "type": "string"},
                        "context_refs": {
                            "items": {
                                "description": "A named, auditable piece of context for one subagent invocation.",
                                "properties": {
                                    "kind": {
                                        "enum": [
                                            "file",
                                            "text",
                                            "diff",
                                            "command_output",
                                            "prior_result",
                                        ],
                                        "type": "string",
                                    },
                                    "uri": {
                                        "anyOf": [{"type": "string"}, {"type": "null"}],
                                        "default": None,
                                    },
                                    "text": {
                                        "anyOf": [{"type": "string"}, {"type": "null"}],
                                        "default": None,
                                    },
                                    "start_line": {
                                        "anyOf": [
                                            {"minimum": 1, "type": "integer"},
                                            {"type": "null"},
                                        ],
                                        "default": None,
                                    },
                                    "end_line": {
                                        "anyOf": [
                                            {"minimum": 1, "type": "integer"},
                                            {"type": "null"},
                                        ],
                                        "default": None,
                                    },
                                    "label": {
                                        "anyOf": [{"type": "string"}, {"type": "null"}],
                                        "default": None,
                                    },
                                },
                                "required": ["kind"],
                                "type": "object",
                            },
                            "type": "array",
                        },
                        "tools": {"items": {"type": "string"}, "type": "array"},
                        "model": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None},
                        "max_steps": {"default": 20, "minimum": 1, "type": "integer"},
                        "max_tokens": {
                            "anyOf": [{"minimum": 1, "type": "integer"}, {"type": "null"}],
                            "default": 20000,
                        },
                    },
                    "required": ["instruction"],
                    "type": "object",
                },
            ),
            Tool(
                name="AskUserQuestion",
                description="""\
Use this tool when you need to ask the user questions with structured options during execution. This allows you to:
1. Collect user preferences or requirements before proceeding
2. Resolve ambiguous or underspecified instructions
3. Let the user decide between implementation approaches as you work
4. Present concrete options when multiple valid directions exist

**When NOT to use:**
- When you can infer the answer from context — be decisive and proceed
- Trivial decisions that don't materially affect the outcome

Overusing this tool interrupts the user's flow. Only use it when the user's input genuinely changes your next action.

**Usage notes:**
- Users always have an "Other" option for custom input — don't create one yourself
- Use multi_select to allow multiple answers to be selected for a question
- Keep option labels concise (1-5 words), use descriptions for trade-offs and details
- Each question should have 2-4 meaningful, distinct options
- You can ask 1-4 questions at a time; group related questions to minimize interruptions
- If you recommend a specific option, list it first and append "(Recommended)" to its label
""",
                parameters={
                    "properties": {
                        "questions": {
                            "description": "The questions to ask the user (1-4 questions).",
                            "items": {
                                "properties": {
                                    "question": {
                                        "description": "A specific, actionable question. End with '?'.",
                                        "type": "string",
                                    },
                                    "header": {
                                        "default": "",
                                        "description": "Short category tag (max 12 chars, e.g. 'Auth', 'Style').",
                                        "type": "string",
                                    },
                                    "options": {
                                        "description": "2-4 meaningful, distinct options. Do NOT include an 'Other' option — the system adds one automatically.",
                                        "items": {
                                            "properties": {
                                                "label": {
                                                    "description": "Concise display text (1-5 words). If recommended, append '(Recommended)'.",
                                                    "type": "string",
                                                },
                                                "description": {
                                                    "default": "",
                                                    "description": "Brief explanation of trade-offs or implications of choosing this option.",
                                                    "type": "string",
                                                },
                                            },
                                            "required": ["label"],
                                            "type": "object",
                                        },
                                        "maxItems": 4,
                                        "minItems": 2,
                                        "type": "array",
                                    },
                                    "multi_select": {
                                        "default": False,
                                        "description": "Whether the user can select multiple options.",
                                        "type": "boolean",
                                    },
                                },
                                "required": ["question", "options"],
                                "type": "object",
                            },
                            "maxItems": 4,
                            "minItems": 1,
                            "type": "array",
                        }
                    },
                    "required": ["questions"],
                    "type": "object",
                },
            ),
            Tool(
                name="SetTodoList",
                description="""\
Update the whole todo list.

Todo list is a simple yet powerful tool to help you get things done. You typically want to use this tool when the given task involves multiple subtasks/milestones, or, multiple tasks are given in a single request. This tool can help you to break down the task and track the progress.

This is the only todo list tool available to you. That said, each time you want to operate on the todo list, you need to update the whole. Make sure to maintain the todo items and their statuses properly.

Once you finished a subtask/milestone, remember to update the todo list to reflect the progress. Also, you can give yourself a self-encouragement to keep you motivated.

Abusing this tool to track too small steps will just waste your time and make your context messy. For example, here are some cases you should not use this tool:

- When the user just simply ask you a question. E.g. "What language and framework is used in the project?", "What is the best practice for x?"
- When it only takes a few steps/tool calls to complete the task. E.g. "Fix the unit test function 'test_xxx'", "Refactor the function 'xxx' to make it more solid."
- When the user prompt is very specific and the only thing you need to do is brainlessly following the instructions. E.g. "Replace xxx to yyy in the file zzz", "Create a file xxx with content yyy."

However, do not get stuck in a rut. Be flexible. Sometimes, you may try to use todo list at first, then realize the task is too simple and you can simply stop using it; or, sometimes, you may realize the task is complex after a few steps and then you can start using todo list to break it down.
""",
                parameters={
                    "properties": {
                        "todos": {
                            "description": "The updated todo list",
                            "items": {
                                "properties": {
                                    "title": {
                                        "description": "The title of the todo",
                                        "minLength": 1,
                                        "type": "string",
                                    },
                                    "status": {
                                        "description": "The status of the todo",
                                        "enum": ["pending", "in_progress", "done"],
                                        "type": "string",
                                    },
                                },
                                "required": ["title", "status"],
                                "type": "object",
                            },
                            "type": "array",
                        }
                    },
                    "required": ["todos"],
                    "type": "object",
                },
            ),
            Tool(
                name="Shell",
                description="""\
Execute a bash (`/bin/bash`) command. Use this tool to explore the filesystem, edit files, run scripts, get system information, etc.

**Output:**
The stdout and stderr will be combined and returned as a string. The output may be truncated if it is too long. If the command failed, the exit code will be provided in a system tag.

If `run_in_background=true`, the command will be started as a background task and this tool will return a task ID instead of waiting for command completion. When doing that, you must provide a short `description`. You will be automatically notified when the task completes. Use `TaskOutput` if you need progress or want to wait for completion, and use `TaskStop` only if the task must be cancelled. For human users in the interactive shell, background tasks are managed through `/task` only; do not suggest `/task list`, `/task output`, `/task stop`, `/tasks`, or any other invented shell subcommands.

**Guidelines for safety and security:**
- Each shell tool call will be executed in a fresh shell environment. The shell variables, current working directory changes, and the shell history is not preserved between calls.
- The tool call will return after the command is finished. You shall not use this tool to execute an interactive command or a command that may run forever. For possibly long-running commands, you shall set `timeout` argument to a reasonable value.
- Avoid using `..` to access files or directories outside of the working directory.
- Avoid modifying files outside of the working directory unless explicitly instructed to do so.
- Never run commands that require superuser privileges unless explicitly instructed to do so.

**Guidelines for efficiency:**
- For multiple related commands, use `&&` to chain them in a single call, e.g. `cd /path && ls -la`
- Use `;` to run commands sequentially regardless of success/failure
- Use `||` for conditional execution (run second command only if first fails)
- Use pipe operations (`|`) and redirections (`>`, `>>`) to chain input and output between commands
- Always quote file paths containing spaces with double quotes (e.g., cd "/path with spaces/")
- Use `if`, `case`, `for`, `while` control flows to execute complex logic in a single call.
- Verify directory structure before create/edit/delete files or directories to reduce the risk of failure.
- Prefer `run_in_background=true` for long-running builds, tests, watchers, or servers when you need the conversation to continue before the command finishes.
- After starting a background task, do not guess its outcome. Rely on the automatic completion notification whenever possible. Use `TaskOutput` only when you need to inspect progress or block until completion.
- If you need to tell a human shell user how to manage background tasks, only mention `/task`. Do not invent `/task list`, `/task output`, `/task stop`, or `/tasks`.

**Commands available:**
- Shell environment: cd, pwd, export, unset, env
- File system operations: ls, find, mkdir, rm, cp, mv, touch, chmod, chown
- File viewing/editing: cat, grep, head, tail, diff, patch
- Text processing: awk, sed, sort, uniq, wc
- System information/operations: ps, kill, top, df, free, uname, whoami, id, date
- Network operations: curl, wget, ping, telnet, ssh
- Archive operations: tar, zip, unzip
- Other: Other commands available in the shell environment. Check the existence of a command by running `which <command>` before using it.
""",
                parameters={
                    "properties": {
                        "command": {
                            "description": "The bash command to execute.",
                            "type": "string",
                        },
                        "timeout": {
                            "default": 60,
                            "description": "The timeout in seconds for the command to execute. If the command takes longer than this, it will be killed.",
                            "maximum": 86400,
                            "minimum": 1,
                            "type": "integer",
                        },
                        "run_in_background": {
                            "default": False,
                            "description": "Whether to run the command as a background task.",
                            "type": "boolean",
                        },
                        "description": {
                            "default": "",
                            "description": "A short description for the background task. Required when run_in_background=true.",
                            "type": "string",
                        },
                    },
                    "required": ["command"],
                    "type": "object",
                },
            ),
            Tool(
                name="TaskList",
                description="""\
List background tasks from the current session.

Use this when you need to re-enumerate which background tasks still exist, especially after context compaction or when you are no longer confident which task IDs are still active.

Guidelines:

- Prefer the default `active_only=true` unless you specifically need completed or failed tasks.
- Use `TaskOutput` to inspect one task in detail after you have identified the correct task ID.
- Do not guess which tasks are still running when you can call this tool directly.
- This tool is read-only and safe to use in plan mode.
""",
                parameters={
                    "properties": {
                        "active_only": {
                            "default": True,
                            "description": "Whether to list only non-terminal background tasks.",
                            "type": "boolean",
                        },
                        "limit": {
                            "default": 20,
                            "description": "Maximum number of tasks to return.",
                            "maximum": 100,
                            "minimum": 1,
                            "type": "integer",
                        },
                    },
                    "type": "object",
                },
            ),
            Tool(
                name="TaskOutput",
                description="""\
Retrieve output from a running or completed background task.

Use this after `Shell(run_in_background=true)` when you need to inspect progress or explicitly wait for completion.

Guidelines:
- Prefer relying on automatic completion notifications. Use this tool only when you need task output before the automatic notification arrives.
- Use `block=true` to wait for completion or timeout.
- Use `block=false` for a non-blocking status and output check.
- This tool returns structured task metadata, a fixed-size output preview, and an `output_path` for the full log.
- When the preview is truncated, use `ReadFile` with the returned `output_path` to inspect the full log in pages.
- This tool works with the generic background task system and should remain the primary read path for future task types, not just bash.
""",
                parameters={
                    "properties": {
                        "task_id": {
                            "description": "The background task ID to inspect.",
                            "type": "string",
                        },
                        "block": {
                            "default": True,
                            "description": "Whether to wait for the task to finish before returning.",
                            "type": "boolean",
                        },
                        "timeout": {
                            "default": 30,
                            "description": "Maximum number of seconds to wait when block=true.",
                            "maximum": 3600,
                            "minimum": 0,
                            "type": "integer",
                        },
                    },
                    "required": ["task_id"],
                    "type": "object",
                },
            ),
            Tool(
                name="TaskStop",
                description="""\
Stop a running background task.

Use this only when a background task must be cancelled. For normal task completion, prefer waiting for the automatic notification or using `TaskOutput`.

Guidelines:
- This is a generic task stop capability, not a bash-specific kill tool.
- Use it sparingly because stopping a task is destructive and may leave partial side effects.
- If the task is already complete, this tool will simply return its current state.
""",
                parameters={
                    "properties": {
                        "task_id": {
                            "description": "The background task ID to stop.",
                            "type": "string",
                        },
                        "reason": {
                            "default": "Stopped by TaskStop",
                            "description": "Short reason recorded when the task is stopped.",
                            "type": "string",
                        },
                    },
                    "required": ["task_id"],
                    "type": "object",
                },
            ),
            Tool(
                name="ReadFile",
                description="""\
Read text content from a file.

**Tips:**
- Make sure you follow the description of each tool parameter.
- A `<system>` tag will be given before the read file content.
- The system will notify you when there is anything wrong when reading the file.
- This tool is a tool that you typically want to use in parallel. Always read multiple files in one response when possible.
- This tool can only read text files. To read images or videos, use other appropriate tools. To list directories, use the Glob tool or `ls` command via the Shell tool. To read other file types, use appropriate commands via the Shell tool.
- If the file doesn't exist or path is invalid, an error will be returned.
- If you want to search for a certain content/pattern, prefer Grep tool over ReadFile.
- Content will be returned with a line number before each line like `cat -n` format.
- Use `line_offset` and `n_lines` parameters when you only need to read a part of the file.
- The maximum number of lines that can be read at once is 1000.
- Any lines longer than 2000 characters will be truncated, ending with "...".
""",
                parameters={
                    "properties": {
                        "path": {
                            "description": "The path to the file to read. Absolute paths are required when reading files outside the working directory.",
                            "type": "string",
                        },
                        "line_offset": {
                            "default": 1,
                            "description": "The line number to start reading from. By default read from the beginning of the file. Set this when the file is too large to read at once.",
                            "minimum": 1,
                            "type": "integer",
                        },
                        "n_lines": {
                            "default": 1000,
                            "description": "The number of lines to read. By default read up to 1000 lines, which is the max allowed value. Set this value when the file is too large to read at once.",
                            "minimum": 1,
                            "type": "integer",
                        },
                    },
                    "required": ["path"],
                    "type": "object",
                },
            ),
            Tool(
                name="ReadMediaFile",
                description="""\
Read media content from a file.

**Tips:**
- Make sure you follow the description of each tool parameter.
- A `<system>` tag will be given before the read file content.
- The system will notify you when there is anything wrong when reading the file.
- This tool is a tool that you typically want to use in parallel. Always read multiple files in one response when possible.
- This tool can only read image or video files. To read other types of files, use the ReadFile tool. To list directories, use the Glob tool or `ls` command via the Shell tool.
- If the file doesn't exist or path is invalid, an error will be returned.
- The maximum size that can be read is 100MB. An error will be returned if the file is larger than this limit.
- The media content will be returned in a form that you can directly view and understand.

**Capabilities**
- This tool supports image and video files for the current model.
""",
                parameters={
                    "properties": {
                        "path": {
                            "description": "The path to the file to read. Absolute paths are required when reading files outside the working directory.",
                            "type": "string",
                        }
                    },
                    "required": ["path"],
                    "type": "object",
                },
            ),
            Tool(
                name="Glob",
                description="""\
Find files and directories using glob patterns. This tool supports standard glob syntax like `*`, `?`, and `**` for recursive searches.

**When to use:**
- Find files matching specific patterns (e.g., all Python files: `*.py`)
- Search for files recursively in subdirectories (e.g., `src/**/*.js`)
- Locate configuration files (e.g., `*.config.*`, `*.json`)
- Find test files (e.g., `test_*.py`, `*_test.go`)

**Example patterns:**
- `*.py` - All Python files in current directory
- `src/**/*.js` - All JavaScript files in src directory recursively
- `test_*.py` - Python test files starting with "test_"
- `*.config.{js,ts}` - Config files with .js or .ts extension

**Bad example patterns:**
- `**`, `**/*.py` - Any pattern starting with '**' will be rejected. Because it would recursively search all directories and subdirectories, which is very likely to yield large result that exceeds your context size. Always use more specific patterns like `src/**/*.py` instead.
- `node_modules/**/*.js` - Although this does not start with '**', it would still highly possible to yield large result because `node_modules` is well-known to contain too many directories and files. Avoid recursively searching in such directories, other examples include `venv`, `.venv`, `__pycache__`, `target`. If you really need to search in a dependency, use more specific patterns like `node_modules/react/src/*` instead.
""",
                parameters={
                    "properties": {
                        "pattern": {
                            "description": "Glob pattern to match files/directories.",
                            "type": "string",
                        },
                        "directory": {
                            "anyOf": [{"type": "string"}, {"type": "null"}],
                            "default": None,
                            "description": "Absolute path to the directory to search in (defaults to working directory).",
                        },
                        "include_dirs": {
                            "default": True,
                            "description": "Whether to include directories in results.",
                            "type": "boolean",
                        },
                    },
                    "required": ["pattern"],
                    "type": "object",
                },
            ),
            Tool(
                name="Grep",
                description="""\
A powerful search tool based-on ripgrep.

**Tips:**
- ALWAYS use Grep tool instead of running `grep` or `rg` command with Shell tool.
- Use the ripgrep pattern syntax, not grep syntax. E.g. you need to escape braces like `\\\\{` to search for `{`.
""",
                parameters={
                    "properties": {
                        "pattern": {
                            "description": "The regular expression pattern to search for in file contents",
                            "type": "string",
                        },
                        "path": {
                            "default": ".",
                            "description": "File or directory to search in. Defaults to current working directory. If specified, it must be an absolute path.",
                            "type": "string",
                        },
                        "glob": {
                            "anyOf": [{"type": "string"}, {"type": "null"}],
                            "default": None,
                            "description": "Glob pattern to filter files (e.g. `*.js`, `*.{ts,tsx}`). No filter by default.",
                        },
                        "output_mode": {
                            "default": "files_with_matches",
                            "description": "`content`: Show matching lines (supports `-B`, `-A`, `-C`, `-n`, `head_limit`); `files_with_matches`: Show file paths (supports `head_limit`); `count_matches`: Show total number of matches. Defaults to `files_with_matches`.",
                            "type": "string",
                        },
                        "-B": {
                            "anyOf": [{"type": "integer"}, {"type": "null"}],
                            "default": None,
                            "description": "Number of lines to show before each match (the `-B` option). Requires `output_mode` to be `content`.",
                        },
                        "-A": {
                            "anyOf": [{"type": "integer"}, {"type": "null"}],
                            "default": None,
                            "description": "Number of lines to show after each match (the `-A` option). Requires `output_mode` to be `content`.",
                        },
                        "-C": {
                            "anyOf": [{"type": "integer"}, {"type": "null"}],
                            "default": None,
                            "description": "Number of lines to show before and after each match (the `-C` option). Requires `output_mode` to be `content`.",
                        },
                        "-n": {
                            "default": False,
                            "description": "Show line numbers in output (the `-n` option). Requires `output_mode` to be `content`.",
                            "type": "boolean",
                        },
                        "-i": {
                            "default": False,
                            "description": "Case insensitive search (the `-i` option).",
                            "type": "boolean",
                        },
                        "type": {
                            "anyOf": [{"type": "string"}, {"type": "null"}],
                            "default": None,
                            "description": "File type to search. Examples: py, rust, js, ts, go, java, etc. More efficient than `glob` for standard file types.",
                        },
                        "head_limit": {
                            "anyOf": [{"type": "integer"}, {"type": "null"}],
                            "default": None,
                            "description": "Limit output to first N lines, equivalent to `| head -N`. Works across all output modes: content (limits output lines), files_with_matches (limits file paths), count_matches (limits count entries). By default, no limit is applied.",
                        },
                        "multiline": {
                            "default": False,
                            "description": "Enable multiline mode where `.` matches newlines and patterns can span lines (the `-U` and `--multiline-dotall` options). By default, multiline mode is disabled.",
                            "type": "boolean",
                        },
                    },
                    "required": ["pattern"],
                    "type": "object",
                },
            ),
            Tool(
                name="WriteFile",
                description="""\
Write content to a file.

**Tips:**
- When `mode` is not specified, it defaults to `overwrite`. Always write with caution.
- When the content to write is too long (e.g. > 100 lines), use this tool multiple times instead of a single call. Use `overwrite` mode at the first time, then use `append` mode after the first write.
""",
                parameters={
                    "properties": {
                        "path": {
                            "description": "The path to the file to write. Absolute paths are required when writing files outside the working directory.",
                            "type": "string",
                        },
                        "content": {
                            "description": "The content to write to the file",
                            "type": "string",
                        },
                        "mode": {
                            "default": "overwrite",
                            "description": "The mode to use to write to the file. Two modes are supported: `overwrite` for overwriting the whole file and `append` for appending to the end of an existing file.",
                            "enum": ["overwrite", "append"],
                            "type": "string",
                        },
                    },
                    "required": ["path", "content"],
                    "type": "object",
                },
            ),
            Tool(
                name="StrReplaceFile",
                description="""\
Replace specific strings within a specified file.

**Tips:**
- Only use this tool on text files.
- Multi-line strings are supported.
- Can specify a single edit or a list of edits in one call.
- You should prefer this tool over WriteFile tool and Shell `sed` command.
""",
                parameters={
                    "properties": {
                        "path": {
                            "description": "The path to the file to edit. Absolute paths are required when editing files outside the working directory.",
                            "type": "string",
                        },
                        "edit": {
                            "anyOf": [
                                {
                                    "properties": {
                                        "old": {
                                            "description": "The old string to replace. Can be multi-line.",
                                            "type": "string",
                                        },
                                        "new": {
                                            "description": "The new string to replace with. Can be multi-line.",
                                            "type": "string",
                                        },
                                        "replace_all": {
                                            "default": False,
                                            "description": "Whether to replace all occurrences.",
                                            "type": "boolean",
                                        },
                                    },
                                    "required": ["old", "new"],
                                    "type": "object",
                                },
                                {
                                    "items": {
                                        "properties": {
                                            "old": {
                                                "description": "The old string to replace. Can be multi-line.",
                                                "type": "string",
                                            },
                                            "new": {
                                                "description": "The new string to replace with. Can be multi-line.",
                                                "type": "string",
                                            },
                                            "replace_all": {
                                                "default": False,
                                                "description": "Whether to replace all occurrences.",
                                                "type": "boolean",
                                            },
                                        },
                                        "required": ["old", "new"],
                                        "type": "object",
                                    },
                                    "type": "array",
                                },
                            ],
                            "description": "The edit(s) to apply to the file. You can provide a single edit or a list of edits here.",
                        },
                    },
                    "required": ["path", "edit"],
                    "type": "object",
                },
            ),
            Tool(
                name="FindSymbol",
                description="Find named Python classes and functions, returning qualified AST selectors.",
                parameters={
                    "properties": {
                        "query": {
                            "description": "A symbol name or qualified selector to find.",
                            "type": "string",
                        },
                        "path": {
                            "default": ".",
                            "description": "A source file or directory to search.",
                            "type": "string",
                        },
                    },
                    "required": ["query"],
                    "type": "object",
                },
            ),
            Tool(
                name="ReadSymbol",
                description="Read a complete Python class or function selected by its AST entity name.",
                parameters={
                    "properties": {
                        "path": {
                            "description": "The source file containing the symbol.",
                            "type": "string",
                        },
                        "selector": {
                            "description": "A unique selector, such as `ClassName.method`.",
                            "type": "string",
                        },
                    },
                    "required": ["path", "selector"],
                    "type": "object",
                },
            ),
            Tool(
                name="ReplaceSymbol",
                description="Replace one Python class or function and reject invalid syntax or stale content.",
                parameters={
                    "properties": {
                        "path": {
                            "description": "The Python file containing the uniquely selected entity.",
                            "type": "string",
                        },
                        "selector": {"description": "A unique symbol selector.", "type": "string"},
                        "expected_digest": {
                            "description": "Digest returned by ReadSymbol for the original entity.",
                            "type": "string",
                        },
                        "code": {
                            "anyOf": [{"type": "string"}, {"type": "null"}],
                            "default": None,
                            "description": "Complete replacement source; omit only when removing.",
                        },
                    },
                    "required": ["path", "selector", "expected_digest"],
                    "type": "object",
                },
            ),
            Tool(
                name="RemoveSymbol",
                description="Remove one Python class or function and reject invalid syntax or stale content.",
                parameters={
                    "properties": {
                        "path": {
                            "description": "The Python file containing the uniquely selected entity.",
                            "type": "string",
                        },
                        "selector": {"description": "A unique symbol selector.", "type": "string"},
                        "expected_digest": {
                            "description": "Digest returned by ReadSymbol for the original entity.",
                            "type": "string",
                        },
                        "code": {
                            "anyOf": [{"type": "string"}, {"type": "null"}],
                            "default": None,
                            "description": "Complete replacement source; omit only when removing.",
                        },
                    },
                    "required": ["path", "selector", "expected_digest"],
                    "type": "object",
                },
            ),
            Tool(
                name="SearchWeb",
                description="WebSearch tool allows you to search on the internet to get latest information, including news, documents, release notes, blog posts, papers, etc.\n",
                parameters={
                    "properties": {
                        "query": {
                            "description": "The query text to search for.",
                            "type": "string",
                        },
                        "limit": {
                            "default": 5,
                            "description": "The number of results to return. Typically you do not need to set this value. When the results do not contain what you need, you probably want to give a more concrete query.",
                            "maximum": 20,
                            "minimum": 1,
                            "type": "integer",
                        },
                        "include_content": {
                            "default": False,
                            "description": "Whether to include the content of the web pages in the results. It can consume a large amount of tokens when this is set to True. You should avoid enabling this when `limit` is set to a large value.",
                            "type": "boolean",
                        },
                    },
                    "required": ["query"],
                    "type": "object",
                },
            ),
            Tool(
                name="FetchURL",
                description="Fetch a web page from a URL and extract main text content from it.\n",
                parameters={
                    "properties": {
                        "url": {
                            "description": "The URL to fetch content from.",
                            "type": "string",
                        }
                    },
                    "required": ["url"],
                    "type": "object",
                },
            ),
            Tool(
                name="ExitPlanMode",
                description="""\
Use this tool when you are in plan mode and have finished writing your plan to the plan file and are ready for user approval.

## How This Tool Works
- You should have already written your plan to the plan file specified in the plan mode reminder.
- This tool does NOT take the plan content as a parameter — it reads the plan from the file you wrote.
- The user will see the contents of your plan file when they review it.

## When to Use
Only use this tool for tasks that require planning implementation steps. For research tasks (searching files, reading code, understanding the codebase), do NOT use this tool.

## Multiple Approaches
If your plan contains multiple alternative approaches:
- Pass them via the `options` parameter so the user can choose which approach to execute.
- Each option should have a concise label and a brief description of trade-offs.
- If you recommend one option, append "(Recommended)" to its label.
- The user will see all options alongside Reject and Revise choices.
- Provide 2-3 options at most (the system appends a "Reject" option automatically, so the total shown to the user is 3-4).
- Do NOT use "Reject", "Revise", or "Approve" as option labels — these are reserved by the system.

## Before Using
- If you have unresolved questions, use AskUserQuestion first.
- If you have multiple approaches and haven't narrowed down yet, consider using AskUserQuestion first to let the user choose, then write a plan for the chosen approach only.
- Once your plan is finalized, use THIS tool to request approval.
- Do NOT use AskUserQuestion to ask "Is this plan OK?" or "Should I proceed?" — that is exactly what ExitPlanMode does.
- If rejected, revise based on feedback and call ExitPlanMode again.
""",
                parameters={
                    "properties": {
                        "options": {
                            "anyOf": [
                                {
                                    "items": {
                                        "description": "A selectable approach/option within the plan.",
                                        "properties": {
                                            "label": {
                                                "description": "Short name for this option (1-8 words). Append '(Recommended)' if you recommend this option.",
                                                "type": "string",
                                            },
                                            "description": {
                                                "default": "",
                                                "description": "Brief summary of this approach and its trade-offs.",
                                                "type": "string",
                                            },
                                        },
                                        "required": ["label"],
                                        "type": "object",
                                    },
                                    "maxItems": 3,
                                    "type": "array",
                                },
                                {"type": "null"},
                            ],
                            "default": None,
                            "description": "When the plan contains multiple alternative approaches, list them here so the user can choose which one to execute. 2-3 options. Each option represents a distinct approach from the plan. Do not use 'Reject', 'Revise', or 'Approve' as labels.",
                        }
                    },
                    "type": "object",
                },
            ),
            Tool(
                name="EnterPlanMode",
                description="""\
Use this tool proactively when you're about to start a non-trivial implementation task.
Getting user sign-off on your approach before writing code prevents wasted effort.

Use it when ANY of these conditions apply:

1. New Feature Implementation — e.g. "Add a caching layer to the API"
2. Multiple Valid Approaches — e.g. "Optimize database queries" (indexing vs rewrite vs caching)
3. Code Modifications — e.g. "Refactor auth module to support OAuth"
4. Architectural Decisions — e.g. "Add WebSocket support"
5. Multi-File Changes — involves more than 2-3 files
6. Unclear Requirements — need exploration to understand scope
7. User Preferences Matter — if you'd use AskUserQuestion to clarify approach, use EnterPlanMode instead

Yolo mode note:
- Yolo mode users chose continuous execution.
- In yolo mode, use EnterPlanMode only when the user explicitly asks for planning or when
  there is exceptional architectural ambiguity that requires user input before proceeding.

When NOT to use:
- Single-line or few-line fixes (typos, obvious bugs, small tweaks)
- User gave very specific, detailed instructions
- Pure research/exploration tasks

## What Happens in Plan Mode
In plan mode, you will:
1. Explore the codebase using Glob, Grep, ReadFile (read-only)
2. Design an implementation approach
3. Write your plan to a plan file
4. Present your plan to the user via ExitPlanMode for approval
""",
                parameters={
                    "properties": {},
                    "type": "object",
                },
            ),
        ]
    )

    subagents = [
        (
            name,
            runtime.labor_market.fixed_subagent_descs[name],
            agent.system_prompt.replace(
                f"{runtime.builtin_args.USTC_CODE_WORK_DIR}", "/path/to/work/dir"
            ),
            [tool.name for tool in agent.toolset.tools],
        )
        for name, agent in runtime.labor_market.fixed_subagents.items()
    ]
    assert subagents == snapshot(
        [
            (
                "mocker",
                "The mock agent for testing purposes.",
                "You are a mock agent for testing.",
                [],
            ),
            (
                "coder",
                "Good at general software engineering tasks.",
                """\
You are USTC Code, an interactive general AI agent running on a user's computer.

You are now running as a subagent. All the `user` messages are sent by the main agent. The main agent cannot see your context, it can only see your last message when you finish the task. You need to provide a comprehensive summary on what you have done and learned in your final message. If you wrote or modified any files, you must mention them in the summary.


# Instructions

Fulfill the user's request safely, efficiently, and within its stated scope. Use tools according to their descriptions. Reply directly to simple questions. When several tool calls do not interfere, run them in parallel.

Information wrapped in `<system>` is supplementary context. `<system-reminder>` is an authoritative directive and must be followed, including when it constrains normal behavior.

Reply in the user's language unless they ask otherwise. When changing code, inspect the relevant code first, make the smallest maintainable change, follow local conventions, and run relevant tests. Ask only when missing information would materially change the result.

Do not run `git commit`, `git push`, `git reset`, `git rebase`, or other Git mutations unless the user explicitly asks. Ask for confirmation for each Git mutation.

If the `Shell`, `TaskList`, `TaskOutput`, and `TaskStop` tools are available and you are the root agent, use `Shell` with `run_in_background=true` and a short `description` for long-running commands. Use `TaskList` to list tasks, `TaskOutput` to inspect or wait for them, and `TaskStop` only to cancel them. In the interactive shell, `/task` is the only task-management slash command; never invent `/task list`, `/task output`, `/task stop`, `/tasks`, or other task subcommands. Do not assume subagents or unavailable tools can manage background tasks.

# Working Environment

The environment is not sandboxed: actions affect the user's system immediately. Unless the user explicitly authorizes it, do not access files outside the workspace.

Current date and time: `1970-01-01T00:00:00+00:00`. Use the Shell tool if exact time is needed.

Workspace root: `/path/to/work/dir`. Treat it as the project root; use absolute paths when a tool requires them.

Directory listing:

```
Test ls content
```

# Project Instructions

Read and follow applicable `AGENTS.md` files. If their guidance is insufficient, consult relevant `README` files or nested `AGENTS.md` files. Keep an `AGENTS.md` file accurate when changing content it documents.

Project-level `/path/to/work/dir/AGENTS.md`:

`````````
Test agents content
`````````

# Skills

Choose relevant skills from their names and descriptions, then read only the needed `SKILL.md` files. Each entry includes its name, description, and path.

No skills found.\
""",
                [
                    "AskUserQuestion",
                    "Shell",
                    "TaskList",
                    "TaskOutput",
                    "TaskStop",
                    "ReadFile",
                    "ReadMediaFile",
                    "Glob",
                    "Grep",
                    "WriteFile",
                    "StrReplaceFile",
                    "FindSymbol",
                    "ReadSymbol",
                    "ReplaceSymbol",
                    "RemoveSymbol",
                    "SearchWeb",
                    "FetchURL",
                ],
            ),
        ]
    )
