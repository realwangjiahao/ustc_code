# Structured Code MVP Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Python entity-level code tools while retaining existing text-based tools as explicit fallbacks.

**Architecture:** Add a Python `ast`-backed service beneath four tools: find, read, replace, and remove a uniquely addressed symbol. Read-only discovery reports a text-fallback result for unsupported code; edits validate the whole candidate file before reusing the existing approval and diff conventions.

**Tech Stack:** Python standard-library `ast` and `hashlib`, Pydantic tool schemas, KaosPath, kosong tooling, pytest.

---

## Chunk 1: Python symbol service and read tools

### Task 1: Define source entities and resolution

**Files:**
- Create: `ustc_code/tools/code/models.py`
- Create: `ustc_code/tools/code/python_ast.py`
- Test: `tests/tools/test_code_structure.py`

- [ ] Write tests for qualified selectors, duplicate candidates, source ranges, and unsupported extensions.
- [ ] Run the focused test and observe it fail because the package does not exist.
- [ ] Implement the smallest Python AST entity index and resolver to pass the tests.
- [ ] Run the focused test again.

### Task 2: Expose safe read tools

**Files:**
- Create: `ustc_code/tools/code/find_symbol.py`
- Create: `ustc_code/tools/code/read_symbol.py`
- Create: `ustc_code/tools/code/__init__.py`
- Test: `tests/tools/test_code_structure.py`

- [ ] Add tests for complete entity reads and the `text_fallback` strategy.
- [ ] Implement the tools with workspace path validation.
- [ ] Verify focused tests pass.

## Chunk 2: Syntax-validated edits and integration

### Task 3: Expose replace and remove tools

**Files:**
- Create: `ustc_code/tools/code/replace_symbol.py`
- Test: `tests/tools/test_code_structure.py`

- [ ] Add tests for digest protection, syntax rejection, replace, remove, and ambiguity rejection.
- [ ] Implement candidate validation, diff display, existing approval action selection, and write.
- [ ] Verify focused tests pass.

### Task 4: Register and verify the feature

**Files:**
- Modify: `ustc_code/agents/default/agent.yaml`
- Modify: `tests/core/test_load_agent.py`

- [ ] Add default-agent registration assertions.
- [ ] Add the four new tools without removing existing file tools.
- [ ] Run focused tests, format/lint/type checks, and the full project test suite.
