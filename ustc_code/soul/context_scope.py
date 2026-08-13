"""Scoped investigation contexts for keeping the root agent's active history small."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from kosong.message import Message

from ustc_code.soul import MaxStepsReached, get_wire_or_none, run_soul, trace_record
from ustc_code.soul.context import Context
from ustc_code.soul.message import system_reminder
from ustc_code.soul.toolset import ToolsetView, UstcCodeToolset
from ustc_code.utils.logging import logger
from ustc_code.utils.path import next_available_rotation
from ustc_code.wire.types import (
    ApprovalRequest,
    ApprovalResponse,
    OrchestrationEvent,
    QuestionRequest,
    SubagentEvent,
    TextPart,
    ThinkPart,
    ToolCallRequest,
    ToolResult,
)

if TYPE_CHECKING:
    from ustc_code.soul.agent import Agent


READ_ONLY_RESEARCH_TOOLS = frozenset({"ReadFile", "ReadMediaFile", "Glob", "Grep"})
INITIAL_SCOPE_KEYWORDS = frozenset(
    {"investigate", "debug", "trace", "analyze", "analyse", "search", "inspect", "诊断", "排查"}
)
HIDDEN_SCOPE_TOOLS = frozenset(
    {
        "WriteFile",
        "StrReplaceFile",
        "ReplaceSymbol",
        "RemoveSymbol",
        "Task",
        "Delegate",
        "CreateSubagent",
        "SetTodoList",
        "TaskList",
        "TaskOutput",
        "TaskStop",
        "EnterPlanMode",
        "ExitPlanMode",
    }
)

SCOPE_SYSTEM_SUFFIX = """
You are running inside an isolated investigation scope. Your job is to investigate the stated
question using read-only inspection. Do not edit files, launch subagents, change plan mode, or
claim that you made a change. Your parent agent cannot see this scope's tool trace.

When finished, return strict JSON only with this schema:
{
  "status": "success" | "partial" | "failed",
  "summary": "concise actionable conclusion",
  "findings": ["fact"],
  "evidence": [{"location": "path:line-range or command",
                "note": "why it supports the conclusion"}],
  "relevant_files": ["path"],
  "recommended_next_actions": ["action for the parent agent"],
  "unresolved_questions": ["unknown"]
}

Do not include a process narrative, markdown fences, or raw tool output. Mark uncertainty in
unresolved_questions instead of presenting it as fact.
""".strip()


@dataclass(frozen=True, slots=True)
class ScopeRequest:
    task: str
    context: str
    trigger: str


@dataclass(frozen=True, slots=True)
class ScopeEvidence:
    location: str
    note: str = ""


@dataclass(frozen=True, slots=True)
class ScopeResult:
    scope_id: str
    status: Literal["success", "partial", "failed"]
    summary: str
    findings: tuple[str, ...] = ()
    evidence: tuple[ScopeEvidence, ...] = ()
    relevant_files: tuple[str, ...] = ()
    recommended_next_actions: tuple[str, ...] = ()
    unresolved_questions: tuple[str, ...] = ()
    artifact_dir: str = ""


class ContextScopePolicy:
    """Conservative, stateful heuristic for spawning one synchronous investigation scope."""

    def __init__(
        self,
        *,
        trigger_steps: int,
        max_scopes_per_turn: int,
        context_char_limit: int,
    ) -> None:
        self._trigger_steps = trigger_steps
        self._max_scopes_per_turn = max_scopes_per_turn
        self._context_char_limit = context_char_limit
        self._scopes_started = 0
        self._recent_observations: list[str] = []
        self.consecutive_research_steps = 0

    def begin_turn(self) -> None:
        self._scopes_started = 0
        self._recent_observations.clear()
        self.consecutive_research_steps = 0

    def initial_request(self, user_task: str) -> ScopeRequest | None:
        """Create a scope before root tool output can inflate the active context."""
        normalized = user_task.lower()
        if self._scopes_started >= self._max_scopes_per_turn or not any(
            keyword in normalized for keyword in INITIAL_SCOPE_KEYWORDS
        ):
            return None
        self._scopes_started += 1
        return ScopeRequest(
            task=f"Investigate: {user_task}",
            context="",
            trigger="initial investigation task classification",
        )

    def observe_step(
        self,
        *,
        goal: str,
        tool_calls: Sequence[object],
        tool_results: Sequence[ToolResult],
    ) -> ScopeRequest | None:
        tool_names = [getattr(getattr(call, "function", None), "name", "") for call in tool_calls]
        is_research = bool(tool_names) and all(
            name in READ_ONLY_RESEARCH_TOOLS for name in tool_names
        )
        if not is_research:
            self.consecutive_research_steps = 0
            self._recent_observations.clear()
            return None

        self.consecutive_research_steps += 1
        self._recent_observations.extend(_render_tool_results(tool_results))
        if (
            self.consecutive_research_steps < self._trigger_steps
            or self._scopes_started >= self._max_scopes_per_turn
        ):
            return None

        self._scopes_started += 1
        context = _truncate_tail("\n".join(self._recent_observations), self._context_char_limit)
        request = ScopeRequest(
            task=f"Investigate: {goal or 'the current repository question'}",
            context=context,
            trigger=f"{self.consecutive_research_steps} consecutive read-only research steps",
        )
        self.consecutive_research_steps = 0
        self._recent_observations.clear()
        return request


class ScopeResultCompiler:
    def __init__(self, *, max_summary_chars: int = 1_200) -> None:
        self._max_summary_chars = max_summary_chars

    def compile(self, output: str, *, scope_id: str, artifact_dir: str) -> ScopeResult:
        payload = _extract_json_object(output)
        if payload is None:
            return ScopeResult(
                scope_id=scope_id,
                status="partial",
                summary=_truncate(
                    output.strip() or "Scope produced no final result.", self._max_summary_chars
                ),
                artifact_dir=artifact_dir,
            )

        status: Literal["success", "partial", "failed"] = "partial"
        candidate_status = payload.get("status")
        if candidate_status in {"success", "partial", "failed"}:
            status = cast(Literal["success", "partial", "failed"], candidate_status)
        evidence = tuple(
            ScopeEvidence(
                location=_clean_text(item.get("location")),
                note=_clean_text(item.get("note")),
            )
            for item in _as_dict_list(payload.get("evidence"))
            if _clean_text(item.get("location"))
        )
        return ScopeResult(
            scope_id=scope_id,
            status=status,
            summary=_truncate(
                _clean_text(payload.get("summary")) or "Scope returned no summary.",
                self._max_summary_chars,
            ),
            findings=tuple(_as_text_list(payload.get("findings"))),
            evidence=evidence,
            relevant_files=tuple(_as_text_list(payload.get("relevant_files"))),
            recommended_next_actions=tuple(_as_text_list(payload.get("recommended_next_actions"))),
            unresolved_questions=tuple(_as_text_list(payload.get("unresolved_questions"))),
            artifact_dir=artifact_dir,
        )


class ContextScopeRunner:
    """Runs an investigation in a child context and returns only a structured handoff."""

    def __init__(self, *, max_summary_chars: int = 1_200, max_steps: int = 12) -> None:
        self._compiler = ScopeResultCompiler(max_summary_chars=max_summary_chars)
        self._max_steps = max_steps

    async def run(self, agent: Agent, request: ScopeRequest) -> ScopeResult:
        from ustc_code.soul.ustc_soul import UstcCodeSoul
        from ustc_code.utils.aioqueue import QueueShutDown
        from ustc_code.wire import Wire

        scope_id = f"scope-{uuid.uuid4().hex[:12]}"
        parent_wire = get_wire_or_none()
        if parent_wire is not None:
            parent_wire.soul_side.send(
                OrchestrationEvent(
                    role="context_scope",
                    stage="started",
                    summary=request.task,
                    subtask_id=scope_id,
                    verdict=request.trigger,
                )
            )
        artifact_dir = agent.runtime.session.context_file.parent / "scopes" / scope_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        context_file = await self._next_context_file(artifact_dir)
        context = Context(file_backend=context_file)
        scoped_runtime = agent.runtime.copy_for_fixed_subagent()
        scoped_toolset = agent.toolset
        if isinstance(agent.toolset, UstcCodeToolset):
            scoped_toolset = ToolsetView(
                agent.toolset,
                {tool.name for tool in agent.toolset.tools if tool.name not in HIDDEN_SCOPE_TOOLS},
                runtime=scoped_runtime,
            )
        scoped_agent = agent.__class__(
            name=f"{agent.name}:scope",
            system_prompt=f"{agent.system_prompt}\n\n{SCOPE_SYSTEM_SUFFIX}",
            toolset=scoped_toolset,
            runtime=scoped_runtime,
        )
        soul = UstcCodeSoul(
            scoped_agent,
            context=context,
            context_scope=True,
            max_steps=self._max_steps,
        )
        prompt = _build_scope_prompt(request)

        async def _forward_scope_events(wire: Wire) -> None:
            ui = wire.ui_side(merge=True)
            while True:
                try:
                    event = await ui.receive()
                except QueueShutDown:
                    return
                if parent_wire is None:
                    continue
                if isinstance(
                    event,
                    ApprovalRequest | ApprovalResponse | ToolCallRequest | QuestionRequest,
                ):
                    parent_wire.soul_side.send(event)
                elif isinstance(event, TextPart | ThinkPart):
                    # The child final answer is an internal structured handoff.
                    # Its tool activity remains visible, while the root agent
                    # receives the parsed result through scope_result_to_message.
                    continue
                else:
                    parent_wire.soul_side.send(
                        SubagentEvent(task_tool_call_id=scope_id, event=event)
                    )

        try:
            await run_soul(
                soul,
                prompt,
                _forward_scope_events,
                asyncio.Event(),
                runtime=soul.runtime,
            )
        except MaxStepsReached as exc:
            result = ScopeResult(
                scope_id=scope_id,
                status="partial",
                summary=(
                    f"Scope reached its step limit ({exc.n_steps}) before returning a conclusion."
                ),
                artifact_dir=str(artifact_dir),
            )
        except Exception as exc:
            logger.exception("Context scope %s failed", scope_id)
            result = ScopeResult(
                scope_id=scope_id,
                status="failed",
                summary=f"Scope failed: {exc}",
                artifact_dir=str(artifact_dir),
            )
        else:
            output = ""
            if context.history and context.history[-1].role == "assistant":
                output = context.history[-1].extract_text("\n")
            result = self._compiler.compile(
                output,
                scope_id=scope_id,
                artifact_dir=str(artifact_dir),
            )

        trace_record(
            source_role="context_scope",
            category="context_scope",
            name="finished",
            status=result.status,
            summary=result.summary,
            payload={
                "scope_id": result.scope_id,
                "artifact_dir": result.artifact_dir,
                "evidence_count": len(result.evidence),
            },
        )
        if parent_wire is not None:
            parent_wire.soul_side.send(
                OrchestrationEvent(
                    role="context_scope",
                    stage="completed" if result.status == "success" else result.status,
                    summary=result.summary,
                    subtask_id=scope_id,
                    verdict=result.status,
                )
            )
        return result

    @staticmethod
    async def _next_context_file(artifact_dir: Path) -> Path:
        path = await next_available_rotation(artifact_dir / "context.jsonl")
        assert path is not None
        return path


def scope_result_to_message(result: ScopeResult) -> Message:
    lines = [
        "<context-scope-result>",
        f"scope_id: {result.scope_id}",
        f"status: {result.status}",
        f"Conclusion: {result.summary}",
    ]
    if result.findings:
        lines.extend(["Findings:", *[f"- {item}" for item in result.findings]])
    if result.evidence:
        lines.append("Evidence:")
        lines.extend(
            f"- {item.location}" + (f": {item.note}" if item.note else "")
            for item in result.evidence
        )
    if result.relevant_files:
        lines.extend(["Relevant files:", *[f"- {item}" for item in result.relevant_files]])
    if result.recommended_next_actions:
        lines.extend(
            [
                "Recommended next actions:",
                *[f"- {item}" for item in result.recommended_next_actions],
            ]
        )
    if result.unresolved_questions:
        lines.extend(
            ["Unresolved questions:", *[f"- {item}" for item in result.unresolved_questions]]
        )
    lines.extend([f"artifact_dir: {result.artifact_dir}", "</context-scope-result>"])
    return Message(role="user", content=[system_reminder("\n".join(lines))])


def _build_scope_prompt(request: ScopeRequest) -> str:
    return (
        f"Scoped task:\n{request.task}\n\n"
        f"Why this scope was created: {request.trigger}\n\n"
        "Evidence collected by the parent so far:\n"
        f"{request.context or '(No useful tool output was available.)'}\n\n"
        "Investigate the root cause or the most useful next technical conclusion."
    )


def _render_tool_results(results: Sequence[ToolResult]) -> list[str]:
    rendered: list[str] = []
    for result in results:
        value = result.return_value
        output = getattr(value, "output", None)
        if isinstance(output, str):
            text = output
        elif isinstance(output, list):
            parts = cast(list[object], output)
            text = "\n".join(part.text for part in parts if isinstance(part, TextPart))
        else:
            text = ""
        if not text:
            text = str(getattr(value, "message", ""))
        if text:
            rendered.append(_truncate(text, 1_500))
    return rendered


def _extract_json_object(text: str) -> dict[str, object] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    candidates = [cleaned]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return cast(dict[str, object], value)
    return None


def _as_text_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    values = cast(list[object], value)
    return [_clean_text(item) for item in values if _clean_text(item)]


def _as_dict_list(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    values = cast(list[object], value)
    return [cast(dict[str, object], item) for item in values if isinstance(item, dict)]


def _clean_text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _truncate(value: str, limit: int) -> str:
    return value if len(value) <= limit else f"{value[: limit - 1]}…"


def _truncate_tail(value: str, limit: int) -> str:
    return value if len(value) <= limit else f"…{value[-(limit - 1) :]}"
