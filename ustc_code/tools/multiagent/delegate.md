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
