from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from ustc_code.orchestrator.subagent import (
    ContextRef,
    ContextResolver,
    ModelResolver,
    SubAgentRunner,
    SubAgentSpec,
    with_max_tokens,
)


def test_subagent_spec_uses_a_bounded_default_budget() -> None:
    spec = SubAgentSpec(instruction="Summarize the failure")

    assert spec.context_refs == []
    assert spec.tools == []
    assert spec.model is None
    assert spec.max_steps == 20
    assert spec.max_tokens == 20_000


def test_subagent_spec_rejects_an_empty_instruction() -> None:
    with pytest.raises(ValidationError, match="instruction"):
        SubAgentSpec(instruction="")


def test_subagent_spec_rejects_recursive_orchestration_tools() -> None:
    with pytest.raises(ValidationError, match="cannot delegate orchestration tools"):
        SubAgentSpec(instruction="Inspect the parser", tools=["Delegate"])


async def test_context_resolver_reads_a_bounded_file_range(tmp_path: Path) -> None:
    source = tmp_path / "parser.py"
    source.write_text("one\ntwo\nthree\nfour\n", encoding="utf-8")
    resolver = ContextResolver(work_dir=tmp_path, max_chars=500)

    context = await resolver.resolve(
        [ContextRef(kind="file", uri="parser.py", start_line=2, end_line=3)]
    )

    assert context.rendered == "[file:parser.py:2-3]\ntwo\nthree"
    assert context.evidence[0].source == "file:parser.py:2-3"
    assert context.evidence[0].excerpt == "two\nthree"


async def test_context_resolver_keeps_explicit_text_when_budget_is_small(tmp_path: Path) -> None:
    (tmp_path / "large.py").write_text("x" * 100, encoding="utf-8")
    resolver = ContextResolver(work_dir=tmp_path, max_chars=30)

    context = await resolver.resolve(
        [
            ContextRef(kind="file", uri="large.py"),
            ContextRef(kind="text", text="parser test fails with an unexpected EOF"),
        ]
    )

    assert context.rendered.startswith("[text:inline]")
    assert "parser test" in context.rendered
    assert context.truncated is True


async def test_context_resolver_rejects_a_file_outside_the_work_dir(tmp_path: Path) -> None:
    resolver = ContextResolver(work_dir=tmp_path)

    with pytest.raises(ValueError, match="outside the work directory"):
        await resolver.resolve([ContextRef(kind="file", uri="../secret.txt")])


def test_model_resolver_rejects_a_model_key_not_in_config(runtime) -> None:
    resolver = ModelResolver(runtime)

    with pytest.raises(ValueError, match="Unknown subagent model key"):
        resolver.resolve("cheap-coder")


def test_with_max_tokens_uses_provider_generation_overrides(runtime) -> None:
    runtime.llm.chat_provider.with_generation_kwargs = lambda **kwargs: (  # type: ignore[attr-defined]
        ("configured", kwargs)
    )

    configured = with_max_tokens(runtime.llm, 123)

    assert configured.chat_provider == ("configured", {"max_tokens": 123})


async def test_runner_normalizes_an_unknown_model_to_a_failed_result(runtime) -> None:
    runner = SubAgentRunner(runtime)

    result = await runner.run(SubAgentSpec(instruction="Inspect the parser", model="cheap-coder"))

    assert result.status == "failed"
    assert result.summary == "Unknown subagent model key: cheap-coder"
