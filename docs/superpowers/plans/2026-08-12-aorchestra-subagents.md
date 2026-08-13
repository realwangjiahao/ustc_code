# AOrchestra-Style Subagents Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an opt-in `Delegate` tool that creates a context-isolated subagent from an explicit instruction, curated context, tool allowlist, model key, and execution budget.

**Architecture:** A `SubAgentRunner` resolves typed context references, chooses either the root LLM or a configured model, and invokes an isolated `UstcCodeSoul` with an invocation-local toolset view. `Delegate` normalizes the final response into a structured result and persists a blackboard entry. The existing `Task` pipeline remains unchanged in this increment.

**Tech Stack:** Python 3.12+, Pydantic, asyncio, kosong, pytest, existing USTC Code wire/approval/tool-policy infrastructure.

---

## Chunk 1: Contract and context resolution

### Task 1: Add typed invocation contracts

**Files:**
- Create: `ustc_code/orchestrator/subagent.py`
- Test: `tests/orchestrator/test_subagent.py`

- [ ] **Step 1: Write failing tests for spec defaults, structured result parsing, and validation.**
- [ ] **Step 2: Run `uv run pytest tests/orchestrator/test_subagent.py -q` and verify failure because the module is absent.**
- [ ] **Step 3: Implement the smallest Pydantic contract models.**
- [ ] **Step 4: Re-run the focused tests and verify they pass.**

### Task 2: Resolve and budget context references

**Files:**
- Modify: `ustc_code/orchestrator/subagent.py`
- Test: `tests/orchestrator/test_subagent.py`

- [ ] **Step 1: Write failing tests for `text`, bounded `file`, and unsupported-reference errors.**
- [ ] **Step 2: Implement a resolver that labels source provenance and applies a total character limit.**
- [ ] **Step 3: Run focused tests.**

## Chunk 2: Capability-safe execution

### Task 3: Add an invocation-local toolset view

**Files:**
- Modify: `ustc_code/soul/toolset.py`
- Test: `tests/core/test_toolset.py`

- [ ] **Step 1: Write failing tests proving the view only advertises and executes allowlisted tools, without mutating its source toolset.**
- [ ] **Step 2: Implement `ToolsetView` as a forwarding allowlist boundary.**
- [ ] **Step 3: Run focused tests.**

### Task 4: Run an isolated subagent

**Files:**
- Modify: `ustc_code/orchestrator/subagent.py`
- Test: `tests/orchestrator/test_subagent.py`

- [ ] **Step 1: Write failing tests for model-key validation and runner failure normalization.**
- [ ] **Step 2: Implement model resolution, isolated context/Soul creation, wire forwarding, step budget, and result normalization.**
- [ ] **Step 3: Run focused tests.**

## Chunk 3: Public tool integration

### Task 5: Add `Delegate`

**Files:**
- Create: `ustc_code/tools/multiagent/delegate.py`
- Create: `ustc_code/tools/multiagent/delegate.md`
- Modify: `ustc_code/tools/multiagent/__init__.py`
- Modify: `ustc_code/agents/default/agent.yaml`
- Modify: `tests/conftest.py`
- Modify: `tests/tools/test_tool_schemas.py`
- Modify: `tests/tools/test_tool_descriptions.py`

- [ ] **Step 1: Write failing schema/description/unit tests for `Delegate`.**
- [ ] **Step 2: Implement the tool as a thin wrapper around `SubAgentRunner` and write successful invocation results to `blackboard.jsonl`.**
- [ ] **Step 3: Enable it alongside legacy `Task`; do not modify legacy execution behavior.**
- [ ] **Step 4: Run focused tests plus `make check` and `make test`.**

## Notes

- No Git metadata exists at `/Users/xiangshanzhui/Desktop/ustc_code`; worktree and commit steps cannot be performed until the repository is restored or initialized.
- `max_tokens` is modeled and reported in this increment. Providers expose different generation controls, so enforcing it uniformly is deferred until provider-level capability support is introduced.
- `diff`, `command_output`, and `prior_result` are accepted as explicit text payloads in this increment. URI-backed retrieval for those kinds and parallel delegation are deferred.
