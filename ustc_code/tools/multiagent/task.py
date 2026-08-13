import asyncio
import json
import re
from pathlib import Path
from typing import override

from kosong.tooling import CallableTool2, ToolError, ToolOk, ToolReturnValue
from pydantic import BaseModel, Field

from ustc_code.orchestrator import (
    BlackboardEntry,
    BlackboardStore,
    ReviewVerdict,
    SubTask,
    SubTaskResult,
)
from ustc_code.soul import MaxStepsReached, get_wire_or_none, run_soul, trace_record
from ustc_code.soul.agent import ORCHESTRATION_ROLE_PROFILES, Agent, Runtime, SubagentRoleProfile
from ustc_code.soul.context import Context
from ustc_code.soul.toolset import ToolsetView, UstcCodeToolset, get_current_tool_call_or_none
from ustc_code.soul.ustc_soul import UstcCodeSoul
from ustc_code.tools.utils import load_desc
from ustc_code.utils.path import next_available_rotation
from ustc_code.wire import Wire
from ustc_code.wire.types import (
    ApprovalRequest,
    ApprovalResponse,
    OrchestrationEvent,
    QuestionRequest,
    SubagentEvent,
    ToolCallRequest,
    WireMessage,
)

# Maximum continuation attempts for task summary
MAX_CONTINUE_ATTEMPTS = 1


CONTINUE_PROMPT = """
Your previous response was too brief. Please provide a more comprehensive summary that includes:

1. Specific technical details and implementations
2. Complete code examples if relevant
3. Detailed findings and analysis
4. All important information that should be aware of by the caller
""".strip()

PLANNER_PROMPT = """
You are the planner in a planner -> worker -> reviewer orchestration.

Task description: {description}

Original request:
{prompt}

Return strict JSON only with this schema:
{{
  "title": "string",
  "objective": "string",
  "prompt": "string",
  "acceptance_criteria": ["string"],
  "review_focus": ["string"]
}}

Rules:
- Produce exactly one focused subtask.
- Keep the worker prompt concrete and execution-oriented.
- Do not use markdown fences.
""".strip()


REVIEWER_PROMPT = """
You are the reviewer in a planner -> worker -> reviewer orchestration.

Original request:
{original_prompt}

Planned subtask:
{subtask_json}

Worker result:
{worker_result}

Blackboard context:
{blackboard_summary}

Return strict JSON only with this schema:
{{
  "verdict": "approved" | "needs_revision",
  "summary": "string",
  "missing_items": ["string"],
  "follow_up": "string"
}}

Rules:
- Approve only if the worker output clearly satisfies the subtask acceptance criteria.
- Prefer concise, concrete feedback.
- Do not use markdown fences.
""".strip()

FILE_RE = re.compile(r"[\w./-]+\.(?:py|ts|js|md|json|toml|yaml|yml|c|cpp|go|rs|java|sh)")


class Params(BaseModel):
    description: str = Field(description="A short (3-5 word) description of the task")
    subagent_name: str = Field(
        description="The name of the specialized subagent to use for this task"
    )
    prompt: str = Field(
        description=(
            "The task for the subagent to perform. "
            "You must provide a detailed prompt with all necessary background information "
            "because the subagent cannot see anything in your context."
        )
    )


class Task(CallableTool2[Params]):
    name: str = "Task"
    params: type[Params] = Params

    def __init__(self, runtime: Runtime):
        super().__init__(
            description=load_desc(
                Path(__file__).parent / "task.md",
                {
                    "SUBAGENTS_MD": "\n".join(
                        f"- `{name}`: {desc}"
                        for name, desc in runtime.labor_market.fixed_subagent_descs.items()
                    ),
                },
            ),
        )
        self._labor_market = runtime.labor_market
        self._session = runtime.session
        self._blackboard = BlackboardStore(runtime.session.context_file.parent)

    async def _get_subagent_context_file(self, suffix: str = "sub") -> Path:
        """Generate a unique context file path for subagent."""
        main_context_file = self._session.context_file
        subagent_base_name = f"{main_context_file.stem}_{suffix}"
        main_context_file.parent.mkdir(parents=True, exist_ok=True)  # just in case
        sub_context_file = await next_available_rotation(
            main_context_file.parent / f"{subagent_base_name}{main_context_file.suffix}"
        )
        assert sub_context_file is not None
        return sub_context_file

    @override
    async def __call__(self, params: Params) -> ToolReturnValue:
        subagents = self._labor_market.subagents

        if params.subagent_name not in subagents:
            return ToolError(
                message=f"Subagent not found: {params.subagent_name}",
                brief="Subagent not found",
            )
        agent = subagents[params.subagent_name]
        try:
            result = await self._run_orchestrated_subagent(agent, params)
            return result
        except Exception as e:
            return ToolError(
                message=f"Failed to run subagent: {e}",
                brief="Failed to run subagent",
            )

    async def _run_orchestrated_subagent(self, agent: Agent, params: Params) -> ToolReturnValue:
        current_tool_call = get_current_tool_call_or_none()
        assert current_tool_call is not None

        await self._emit_orchestration_event(
            role="planner",
            stage="started",
            summary="Decomposing the task into a focused subtask.",
        )
        planner_response = await self._run_subagent(
            agent,
            PLANNER_PROMPT.format(description=params.description, prompt=params.prompt),
            role_profile=ORCHESTRATION_ROLE_PROFILES["planner"],
            context_suffix="planner",
            continue_if_brief=False,
        )
        if isinstance(planner_response, ToolError):
            return planner_response
        subtask = self._parse_subtask(params.prompt, planner_response.output)
        await self._blackboard.append(
            BlackboardEntry(
                role="planner",
                kind="plan",
                title=subtask.title,
                summary=subtask.objective,
                subtask_id=subtask.id,
                payload=subtask.model_dump(),
            )
        )
        await self._emit_orchestration_event(
            role="planner",
            stage="completed",
            summary=subtask.title,
            subtask_id=subtask.id,
        )

        await self._emit_orchestration_event(
            role="worker",
            stage="started",
            summary="Executing the planned subtask.",
            subtask_id=subtask.id,
        )
        worker_prompt = await self._build_worker_prompt(params.prompt, subtask)
        worker_response = await self._run_subagent(
            agent,
            worker_prompt,
            role_profile=ORCHESTRATION_ROLE_PROFILES["worker"],
            context_suffix="worker",
            continue_if_brief=True,
        )
        if isinstance(worker_response, ToolError):
            return worker_response
        result = self._build_subtask_result(subtask, worker_response.output)
        await self._blackboard.append(
            BlackboardEntry(
                role="worker",
                kind="result",
                title=subtask.title,
                summary=result.summary[:300],
                subtask_id=subtask.id,
                payload=result.model_dump(),
            )
        )
        await self._emit_orchestration_event(
            role="worker",
            stage="completed",
            summary=result.status,
            subtask_id=subtask.id,
        )

        await self._emit_orchestration_event(
            role="reviewer",
            stage="started",
            summary="Reviewing worker output against the plan.",
            subtask_id=subtask.id,
        )
        reviewer_prompt = REVIEWER_PROMPT.format(
            original_prompt=params.prompt,
            subtask_json=subtask.model_dump_json(indent=2),
            worker_result=result.summary,
            blackboard_summary=await self._blackboard.render_recent_summary(),
        )
        reviewer_response = await self._run_subagent(
            agent,
            reviewer_prompt,
            role_profile=ORCHESTRATION_ROLE_PROFILES["reviewer"],
            context_suffix="reviewer",
            continue_if_brief=False,
        )
        if isinstance(reviewer_response, ToolError):
            return reviewer_response
        verdict = self._parse_review_verdict(subtask, reviewer_response.output)
        await self._blackboard.append(
            BlackboardEntry(
                role="reviewer",
                kind="review",
                title=subtask.title,
                summary=verdict.summary,
                subtask_id=subtask.id,
                payload=verdict.model_dump(),
            )
        )
        await self._emit_orchestration_event(
            role="reviewer",
            stage="completed",
            summary=verdict.summary,
            subtask_id=subtask.id,
            verdict=verdict.verdict,
        )

        blackboard_path = self._blackboard.path
        report = self._compose_report(subtask, result, verdict, blackboard_path)
        return ToolOk(output=report)

    async def _run_subagent(
        self,
        agent: Agent,
        prompt: str,
        *,
        role_profile: SubagentRoleProfile,
        context_suffix: str,
        continue_if_brief: bool,
    ) -> ToolOk | ToolError:
        """Run subagent with optional continuation for task summary."""
        super_wire = get_wire_or_none()
        assert super_wire is not None
        current_tool_call = get_current_tool_call_or_none()
        assert current_tool_call is not None
        current_tool_call_id = current_tool_call.id

        def _super_wire_send(msg: WireMessage) -> None:
            if isinstance(
                msg,
                ApprovalRequest | ApprovalResponse | ToolCallRequest | QuestionRequest,
            ):
                # Requests (and their resolution signals) should stay at the root wire level.
                super_wire.soul_side.send(msg)
                return

            event = SubagentEvent(
                task_tool_call_id=current_tool_call_id,
                event=msg,
            )
            super_wire.soul_side.send(event)

        async def _ui_loop_fn(wire: Wire) -> None:
            wire_ui = wire.ui_side(merge=True)
            while True:
                msg = await wire_ui.receive()
                _super_wire_send(msg)

        subagent_context_file = await self._get_subagent_context_file(context_suffix)
        context = Context(file_backend=subagent_context_file)
        scoped_toolset = agent.toolset
        if isinstance(agent.toolset, UstcCodeToolset):
            allowed_tools = {
                tool.name
                for tool in agent.toolset.tools
                if tool.name not in role_profile.hidden_tools
            }
            scoped_toolset = ToolsetView(
                agent.toolset,
                allowed_tools,
                runtime=agent.runtime,
            )
        scoped_agent = Agent(
            name=f"{agent.name}:{role_profile.role}",
            system_prompt=f"{agent.system_prompt}\n\n{role_profile.system_suffix}",
            toolset=scoped_toolset,
            runtime=agent.runtime,
        )
        soul = UstcCodeSoul(scoped_agent, context=context)

        try:
            await run_soul(soul, prompt, _ui_loop_fn, asyncio.Event(), runtime=soul.runtime)
        except MaxStepsReached as e:
            return ToolError(
                message=(
                    f"Max steps {e.n_steps} reached when running subagent. "
                    "Please try splitting the task into smaller subtasks."
                ),
                brief="Max steps reached",
            )

        _error_msg = (
            "The subagent seemed not to run properly. Maybe you have to do the task yourself."
        )

        # Check if the subagent context is valid
        if len(context.history) == 0 or context.history[-1].role != "assistant":
            return ToolError(message=_error_msg, brief="Failed to run subagent")

        final_response = context.history[-1].extract_text(sep="\n")

        # Check if response is too brief, if so, run again with continuation prompt
        n_attempts_remaining = MAX_CONTINUE_ATTEMPTS
        if continue_if_brief and len(final_response) < 200 and n_attempts_remaining > 0:
            await run_soul(
                soul, CONTINUE_PROMPT, _ui_loop_fn, asyncio.Event(), runtime=soul.runtime
            )

            if len(context.history) == 0 or context.history[-1].role != "assistant":
                return ToolError(message=_error_msg, brief="Failed to run subagent")
            final_response = context.history[-1].extract_text(sep="\n")

        return ToolOk(output=final_response)

    async def _emit_orchestration_event(
        self,
        *,
        role: str,
        stage: str,
        summary: str,
        subtask_id: str = "",
        verdict: str = "",
    ) -> None:
        wire = get_wire_or_none()
        if wire is None:
            return
        wire.soul_side.send(
            OrchestrationEvent(
                role=role,
                stage=stage,
                summary=summary,
                subtask_id=subtask_id,
                verdict=verdict,
            )
        )
        trace_record(
            source_role="orchestrator",
            category="orchestration",
            name="event",
            summary=summary,
            payload={
                "role": role,
                "stage": stage,
                "subtask_id": subtask_id,
                "verdict": verdict,
            },
        )

    async def _build_worker_prompt(self, original_prompt: str, subtask: SubTask) -> str:
        blackboard_summary = await self._blackboard.render_recent_summary()
        acceptance = (
            "\n".join(f"- {item}" for item in subtask.acceptance_criteria)
            or "- Complete the subtask."
        )
        return (
            "You are the worker in a planner -> worker -> reviewer orchestration.\n\n"
            f"Original request:\n{original_prompt}\n\n"
            f"Subtask title: {subtask.title}\n"
            f"Objective: {subtask.objective}\n\n"
            f"Worker prompt:\n{subtask.prompt}\n\n"
            f"Acceptance criteria:\n{acceptance}\n\n"
            f"Blackboard context:\n{blackboard_summary}"
        )

    def _parse_subtask(self, original_prompt: str, planner_output: str) -> SubTask:
        data = self._extract_json_object(planner_output)
        if data is not None:
            try:
                return SubTask.model_validate(data)
            except Exception:
                pass
        cleaned = planner_output.strip()
        title = cleaned.splitlines()[0][:80] if cleaned else "Planned subtask"
        return SubTask(
            title=title or "Planned subtask",
            objective=cleaned or original_prompt,
            prompt=cleaned or original_prompt,
            acceptance_criteria=["Produce a concrete result for the requested task."],
            review_focus=["Check completeness and correctness."],
        )

    def _build_subtask_result(self, subtask: SubTask, worker_output: str) -> SubTaskResult:
        changed_files: list[str] = []
        for match in FILE_RE.findall(worker_output):
            if match not in changed_files:
                changed_files.append(match)
        deliverables = [
            line.strip("- ").strip()
            for line in worker_output.splitlines()
            if line.strip().startswith("- ")
        ]
        return SubTaskResult(
            subtask_id=subtask.id,
            status="completed",
            summary=worker_output.strip(),
            changed_files=changed_files,
            deliverables=deliverables[:10],
        )

    def _parse_review_verdict(self, subtask: SubTask, reviewer_output: str) -> ReviewVerdict:
        data = self._extract_json_object(reviewer_output)
        if data is not None:
            try:
                merged = {"subtask_id": subtask.id, **data}
                return ReviewVerdict.model_validate(merged)
            except Exception:
                pass
        lowered = reviewer_output.lower()
        verdict = (
            "needs_revision"
            if any(token in lowered for token in ("missing", "gap", "needs revision", "not enough"))
            else "approved"
        )
        return ReviewVerdict(
            subtask_id=subtask.id,
            verdict=verdict,
            summary=reviewer_output.strip() or "No reviewer summary provided.",
        )

    def _extract_json_object(self, text: str) -> dict | None:
        text = text.strip()
        if not text:
            return None
        candidates = [text]
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and start < end:
            candidates.append(text[start : end + 1])
        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
        return None

    def _compose_report(
        self,
        subtask: SubTask,
        result: SubTaskResult,
        verdict: ReviewVerdict,
        blackboard_path: Path,
    ) -> str:
        acceptance = "\n".join(f"- {item}" for item in subtask.acceptance_criteria) or "- None"
        review_focus = "\n".join(f"- {item}" for item in subtask.review_focus) or "- None"
        changed_files = "\n".join(f"- {path}" for path in result.changed_files) or "- None detected"
        missing_items = "\n".join(f"- {item}" for item in verdict.missing_items) or "- None"
        return (
            f"Planner -> Worker -> Reviewer orchestration finished for subtask `{subtask.id}`.\n\n"
            f"Planner\n"
            f"- Title: {subtask.title}\n"
            f"- Objective: {subtask.objective}\n"
            f"- Acceptance criteria:\n{acceptance}\n"
            f"- Review focus:\n{review_focus}\n\n"
            f"Worker\n"
            f"{result.summary}\n\n"
            f"Worker changed files\n{changed_files}\n\n"
            f"Reviewer\n"
            f"- Verdict: {verdict.verdict}\n"
            f"- Summary: {verdict.summary}\n"
            f"- Missing items:\n{missing_items}\n"
            f"- Follow-up: {verdict.follow_up or 'None'}\n\n"
            f"Blackboard\n"
            f"- Path: {blackboard_path}"
        )
