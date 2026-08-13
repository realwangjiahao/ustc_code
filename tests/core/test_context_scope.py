from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Self, cast

import pytest
from kosong.chat_provider import StreamedMessagePart, ThinkingEffort, TokenUsage
from kosong.message import Message, TextPart, ToolCall
from kosong.tooling import CallableTool2, Tool, ToolOk, ToolResult, ToolReturnValue
from kosong.tooling import Toolset as KosongToolset
from pydantic import BaseModel

from ustc_code.llm import LLM
from ustc_code.soul import run_soul
from ustc_code.soul.agent import Agent, Runtime
from ustc_code.soul.context import Context
from ustc_code.soul.context_scope import (
    ContextScopePolicy,
    ScopeResultCompiler,
    scope_result_to_message,
)
from ustc_code.soul.ustc_soul import UstcCodeSoul
from ustc_code.utils.aioqueue import QueueShutDown
from ustc_code.wire import Wire
from ustc_code.wire.types import OrchestrationEvent, SubagentEvent


def _tool_call(name: str, call_id: str) -> ToolCall:
    return ToolCall(
        id=call_id,
        function=ToolCall.FunctionBody(name=name, arguments="{}"),
    )


def _tool_result(call_id: str, output: str) -> ToolResult:
    return ToolResult(tool_call_id=call_id, return_value=ToolOk(output=output))


def test_policy_scopes_after_consecutive_read_only_research_steps() -> None:
    policy = ContextScopePolicy(trigger_steps=3, max_scopes_per_turn=2, context_char_limit=500)

    assert (
        policy.observe_step(
            goal="Fix parser escaping",
            tool_calls=[_tool_call("Grep", "call-1")],
            tool_results=[_tool_result("call-1", "parser.py:88: parse_escape")],
        )
        is None
    )
    assert (
        policy.observe_step(
            goal="Fix parser escaping",
            tool_calls=[_tool_call("ReadFile", "call-2")],
            tool_results=[_tool_result("call-2", "def parse_escape(value): ...")],
        )
        is None
    )

    request = policy.observe_step(
        goal="Fix parser escaping",
        tool_calls=[_tool_call("Grep", "call-3")],
        tool_results=[_tool_result("call-3", "tests/test_parser.py:42")],
    )

    assert request is not None
    assert request.task == "Investigate: Fix parser escaping"
    assert request.trigger == "3 consecutive read-only research steps"
    assert "parser.py:88" in request.context
    assert "tests/test_parser.py:42" in request.context


def test_policy_resets_when_a_step_is_not_read_only_research() -> None:
    policy = ContextScopePolicy(trigger_steps=2, max_scopes_per_turn=2, context_char_limit=500)
    policy.observe_step(
        goal="Trace cache invalidation",
        tool_calls=[_tool_call("Grep", "call-1")],
        tool_results=[_tool_result("call-1", "cache.py")],
    )

    request = policy.observe_step(
        goal="Trace cache invalidation",
        tool_calls=[_tool_call("WriteFile", "call-2")],
        tool_results=[_tool_result("call-2", "written")],
    )

    assert request is None
    assert policy.consecutive_research_steps == 0


def test_policy_scopes_explicit_investigation_before_root_runs_tools() -> None:
    policy = ContextScopePolicy(trigger_steps=3, max_scopes_per_turn=2, context_char_limit=500)

    request = policy.initial_request("Investigate the parser escaping failure")

    assert request is not None
    assert request.task == "Investigate: Investigate the parser escaping failure"
    assert request.context == ""
    assert request.trigger == "initial investigation task classification"


def test_scope_keeps_shell_available_for_read_only_system_inspection() -> None:
    from ustc_code.soul.context_scope import HIDDEN_SCOPE_TOOLS

    assert "Shell" not in HIDDEN_SCOPE_TOOLS
    assert "Delegate" in HIDDEN_SCOPE_TOOLS


def test_scope_result_compiler_keeps_structured_evidence_and_bounds_parent_message() -> None:
    compiler = ScopeResultCompiler(max_summary_chars=500)
    result = compiler.compile(
        """
        {"status":"success","summary":"Parser.parse double-unescapes quoted values.",
        "findings":["The slash is consumed in two branches."],
        "evidence":[{"location":"ustc_code/parser.py:84-101","note":"Both branches consume the slash."}],
        "relevant_files":["ustc_code/parser.py","tests/test_parser.py"],
        "recommended_next_actions":["Add a regression test before editing the parser."],
        "unresolved_questions":[]}
        """,
        scope_id="scope-123",
        artifact_dir="/tmp/scopes/scope-123",
    )

    message = scope_result_to_message(result)
    text = message.extract_text("\n")

    assert result.status == "success"
    assert result.evidence[0].location == "ustc_code/parser.py:84-101"
    assert message.role == "user"
    assert "<system-reminder>" in text
    assert "Parser.parse double-unescapes quoted values." in text
    assert "ustc_code/parser.py:84-101" in text
    assert "Add a regression test" in text
    assert "artifact_dir: /tmp/scopes/scope-123" in text
    assert "The slash is consumed in two branches." in text


def test_scope_result_compiler_falls_back_to_partial_result_for_non_json_output() -> None:
    result = ScopeResultCompiler(max_summary_chars=80).compile(
        "I found the likely issue in cache.py after following invalidation calls.",
        scope_id="scope-456",
        artifact_dir="/tmp/scopes/scope-456",
    )

    assert result.status == "partial"
    assert (
        result.summary == "I found the likely issue in cache.py after following invalidation calls."
    )
    assert result.evidence == ()


def test_scope_result_message_does_not_become_the_next_user_goal() -> None:
    result = ScopeResultCompiler().compile(
        '{"status":"success","summary":"Found it."}',
        scope_id="scope-789",
        artifact_dir="/tmp/scopes/scope-789",
    )

    message = scope_result_to_message(result)

    first_part = message.content[0]
    assert isinstance(first_part, TextPart)
    assert message == Message(role="user", content=[TextPart(text=first_part.text)])
    assert first_part.text.startswith("<system-reminder>")


class _Stream:
    def __init__(self, parts: Sequence[StreamedMessagePart]) -> None:
        self._parts = iter(parts)

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> StreamedMessagePart:
        try:
            return next(self._parts)
        except StopIteration as exc:
            raise StopAsyncIteration from exc

    @property
    def id(self) -> str:
        return "scope-test"

    @property
    def usage(self) -> TokenUsage | None:
        return None


class _SequenceProvider:
    name = "scope-sequence"

    def __init__(self, sequences: Sequence[Sequence[StreamedMessagePart]]) -> None:
        self._sequences = list(sequences)
        self._index = 0

    @property
    def model_name(self) -> str:
        return self.name

    @property
    def thinking_effort(self) -> ThinkingEffort | None:
        return None

    async def generate(
        self,
        system_prompt: str,
        tools: Sequence[Tool],
        history: Sequence[Message],
    ) -> _Stream:
        sequence = self._sequences[self._index]
        self._index += 1
        return _Stream(sequence)

    def with_thinking(self, effort: ThinkingEffort) -> Self:
        return self


class _ReadParams(BaseModel):
    pass


class _ReadOnlyTool(CallableTool2[_ReadParams]):
    name = "Grep"
    description = "Return a fixed read-only repository observation."
    params = _ReadParams

    async def __call__(self, params: _ReadParams) -> ToolReturnValue:
        return ToolOk(output="ustc_code/parser.py:84-101: escaping branch")


async def _drain_wire(wire: Wire) -> None:
    ui = wire.ui_side(merge=True)
    while True:
        try:
            await ui.receive()
        except QueueShutDown:
            return


def _scope_test_runtime(runtime: Runtime, llm: LLM) -> Runtime:
    return Runtime(
        config=runtime.config,
        llm=llm,
        session=runtime.session,
        builtin_args=runtime.builtin_args,
        denwa_renji=runtime.denwa_renji,
        approval=runtime.approval,
        labor_market=runtime.labor_market,
        environment=runtime.environment,
        notifications=runtime.notifications,
        background_tasks=runtime.background_tasks,
        skills=runtime.skills,
        oauth=runtime.oauth,
        trace_store=runtime.trace_store,
        additional_dirs=runtime.additional_dirs,
        role="root",
    )


@pytest.mark.asyncio
async def test_root_runs_explicit_investigation_in_scope_before_continuing(
    runtime: Runtime,
    tmp_path: Path,
) -> None:
    runtime.config.loop_control.context_scope_trigger_steps = 3
    provider = _SequenceProvider(
        [
            [
                TextPart(
                    text=(
                        '{"status":"success","summary":"Escaping is double-consumed.",'
                        '"evidence":[{"location":"ustc_code/parser.py:84-101",'
                        '"note":"two branches consume the slash"}],'
                        '"recommended_next_actions":["Add a regression test."]}'
                    )
                )
            ],
            [TextPart(text="I will add the regression test next.")],
        ]
    )
    llm = LLM(chat_provider=provider, max_context_size=100_000, capabilities=set())
    tool = _ReadOnlyTool()
    agent = Agent(
        name="Scope test agent",
        system_prompt="Investigate carefully.",
        toolset=cast(
            KosongToolset,
            type(
                "Toolset",
                (),
                {
                    "tools": [tool.base],
                    "handle": lambda _, call: ToolResult(
                        tool_call_id=call.id,
                        return_value=ToolOk(output="ustc_code/parser.py:84-101: escaping branch"),
                    ),
                },
            )(),
        ),
        runtime=_scope_test_runtime(runtime, llm),
    )
    context = Context(file_backend=tmp_path / "history.jsonl")
    soul = UstcCodeSoul(agent, context=context)

    await run_soul(
        soul,
        "Investigate parser escaping",
        _drain_wire,
        asyncio.Event(),
        runtime=agent.runtime,
    )

    root_text = "\n".join(message.extract_text("\n") for message in context.history)
    scope_files = list(
        (agent.runtime.session.context_file.parent / "scopes").glob("*/context_*.jsonl")
    )

    assert "Escaping is double-consumed." in root_text
    assert "Add a regression test." in root_text
    assert '"status":"success"' not in root_text
    assert context.history[-1].extract_text(" ") == "I will add the regression test next."
    assert len(scope_files) == 1
    assert "Escaping is double-consumed." in scope_files[0].read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_context_scope_forwards_tool_trace_but_not_child_json_handoff_to_parent_wire(
    runtime: Runtime,
    tmp_path: Path,
) -> None:
    provider = _SequenceProvider(
        [
            [TextPart(text='{"status":"success","summary":"Found it."}')],
            [TextPart(text="Root response")],
        ]
    )
    llm = LLM(chat_provider=provider, max_context_size=100_000, capabilities=set())
    tool = _ReadOnlyTool()
    agent = Agent(
        name="Scope trace agent",
        system_prompt="Investigate carefully.",
        toolset=cast(
            KosongToolset,
            type(
                "Toolset",
                (),
                {
                    "tools": [tool.base],
                    "handle": lambda _, call: ToolResult(
                        tool_call_id=call.id,
                        return_value=ToolOk(output="ustc_code/parser.py:84-101: escaping branch"),
                    ),
                },
            )(),
        ),
        runtime=_scope_test_runtime(runtime, llm),
    )
    soul = UstcCodeSoul(agent, context=Context(file_backend=tmp_path / "history.jsonl"))
    events: list[object] = []

    async def collect(wire: Wire) -> None:
        ui = wire.ui_side(merge=True)
        while True:
            try:
                events.append(await ui.receive())
            except QueueShutDown:
                return

    await run_soul(
        soul, "Investigate parser escaping", collect, asyncio.Event(), runtime=agent.runtime
    )

    scope_events = [event for event in events if isinstance(event, OrchestrationEvent)]
    assert [(event.role, event.stage) for event in scope_events] == [
        ("context_scope", "started"),
        ("context_scope", "completed"),
    ]
    assert scope_events[0].summary == "Investigate: Investigate parser escaping"
    assert scope_events[1].summary == "Found it."
    assert not any(
        isinstance(event, SubagentEvent)
        and isinstance(event.event, TextPart)
        and "Found it." in event.event.text
        for event in events
    )
