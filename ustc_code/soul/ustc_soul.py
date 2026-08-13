from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeVar, cast

import kosong
import tenacity
from kosong import StepResult
from kosong.chat_provider import (
    APIConnectionError,
    APIEmptyResponseError,
    APIStatusError,
    APITimeoutError,
    RetryableChatProvider,
)
from kosong.message import Message
from tenacity import RetryCallState, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from ustc_code.background import build_active_task_snapshot
from ustc_code.llm import ModelCapability
from ustc_code.notifications import (
    NotificationView,
    build_notification_message,
    extract_notification_ids,
)
from ustc_code.skill import Skill, read_skill_text
from ustc_code.skill.flow import Flow, FlowEdge, FlowNode, parse_choice
from ustc_code.soul import (
    LLMNotSet,
    LLMNotSupported,
    MaxStepsReached,
    Soul,
    StatusSnapshot,
    set_trace_scope,
    trace_record,
    trace_record_async,
    wire_send,
)
from ustc_code.soul.agent import Agent, Runtime
from ustc_code.soul.compaction import (
    CompactionResult,
    StructuredCompaction,
    estimate_text_tokens,
    should_auto_compact,
)
from ustc_code.soul.context import Context
from ustc_code.soul.context_scope import (
    ContextScopePolicy,
    ContextScopeRunner,
    scope_result_to_message,
)
from ustc_code.soul.dynamic_injection import (
    DynamicInjection,
    DynamicInjectionProvider,
    normalize_history,
)
from ustc_code.soul.dynamic_injections.plan_mode import PlanModeInjectionProvider
from ustc_code.soul.execution_state import (
    DecisionRecord,
    ExecutionPhase,
    StepPlan,
    VerificationRecord,
)
from ustc_code.soul.message import (
    check_message,
    is_system_reminder_message,
    step_plan_prompt,
    system,
    system_reminder,
    tool_result_to_message,
)
from ustc_code.soul.slash import registry as soul_slash_registry
from ustc_code.soul.toolset import UstcCodeToolset
from ustc_code.tools.dmail import NAME as SendDMail_NAME
from ustc_code.tools.utils import ToolRejectedError
from ustc_code.utils.logging import logger
from ustc_code.utils.slashcmd import SlashCommand, parse_slash_command_call
from ustc_code.wire.file import WireFile
from ustc_code.wire.types import (
    ApprovalRequest,
    ApprovalResponse,
    CompactionBegin,
    CompactionEnd,
    ContentPart,
    ExecutionPhaseBegin,
    ExecutionPhaseEnd,
    MCPLoadingBegin,
    MCPLoadingEnd,
    StatusUpdate,
    SteerInput,
    StepBegin,
    StepInterrupted,
    TextPart,
    ToolResult,
    TurnBegin,
    TurnEnd,
)

if TYPE_CHECKING:

    def type_check(soul: UstcCodeSoul):
        _: Soul = soul


SKILL_COMMAND_PREFIX = "skill:"
FLOW_COMMAND_PREFIX = "flow:"
DEFAULT_MAX_FLOW_MOVES = 1000
T = TypeVar("T")


type StepStopReason = Literal["no_tool_calls", "tool_rejected"]


@dataclass(frozen=True, slots=True)
class StepOutcome:
    stop_reason: StepStopReason
    assistant_message: Message


type TurnStopReason = StepStopReason


@dataclass(frozen=True, slots=True)
class TurnOutcome:
    stop_reason: TurnStopReason
    final_message: Message | None
    step_count: int


class UstcCodeSoul:
    """The soul of USTC Code."""

    def __init__(
        self,
        agent: Agent,
        *,
        context: Context,
        context_scope: bool = False,
        max_steps: int | None = None,
    ):
        """
        Initialize the soul.

        Args:
            agent (Agent): The agent to run.
            context (Context): The context of the agent.
        """
        self._agent = agent
        self._runtime = agent.runtime
        self._denwa_renji = agent.runtime.denwa_renji
        self._approval = agent.runtime.approval
        self._context = context
        self._loop_control = agent.runtime.config.loop_control
        self._compaction = StructuredCompaction()  # TODO: maybe configurable and composable
        self._is_context_scope = context_scope
        self._max_steps = max_steps or self._loop_control.max_steps_per_turn
        self._context_scope_policy = ContextScopePolicy(
            trigger_steps=self._loop_control.context_scope_trigger_steps,
            max_scopes_per_turn=self._loop_control.context_scope_max_scopes_per_turn,
            context_char_limit=self._loop_control.context_scope_context_char_limit,
        )
        self._context_scope_runner = ContextScopeRunner(
            max_summary_chars=self._loop_control.context_scope_result_char_limit,
            max_steps=self._loop_control.context_scope_max_steps,
        )

        for tool in agent.toolset.tools:
            if tool.name == SendDMail_NAME:
                self._checkpoint_with_user_message = True
                break
        else:
            self._checkpoint_with_user_message = False

        self._steer_queue: asyncio.Queue[str | list[ContentPart]] = asyncio.Queue()
        self._current_phase: ExecutionPhase = ExecutionPhase.FINALIZE
        self._last_decision: DecisionRecord | None = None
        self._last_observation: DecisionRecord | None = None
        self._last_step_plan: StepPlan | None = None
        self._last_verification: VerificationRecord | None = None
        self._active_step_number = 0
        self._active_turn_number = 0
        self._plan_mode: bool = self._runtime.session.state.plan_mode
        self._plan_session_id: str | None = self._runtime.session.state.plan_session_id
        # Pre-warm slug cache so the persisted slug survives process restarts
        if self._plan_session_id is not None and self._runtime.session.state.plan_slug is not None:
            from ustc_code.tools.plan.heroes import seed_slug_cache

            seed_slug_cache(self._plan_session_id, self._runtime.session.state.plan_slug)
        self._pending_plan_activation_injection: bool = False
        if self._plan_mode:
            self._ensure_plan_session_id()
        self._injection_providers: list[DynamicInjectionProvider] = [
            PlanModeInjectionProvider(),
        ]
        if self._runtime.role == "root":
            self._runtime.notifications.ack_ids("llm", extract_notification_ids(context.history))

        # Bind plan mode state to tools that support it
        self._bind_plan_mode_tools()

        self._slash_commands = self._build_slash_commands()
        self._slash_command_map = self._index_slash_commands(self._slash_commands)

    @property
    def name(self) -> str:
        return self._agent.name

    @property
    def model_name(self) -> str:
        return self._runtime.llm.chat_provider.model_name if self._runtime.llm else ""

    @property
    def model_capabilities(self) -> set[ModelCapability] | None:
        if self._runtime.llm is None:
            return None
        return self._runtime.llm.capabilities

    @property
    def plan_mode(self) -> bool:
        """Whether plan mode (read-only research and planning) is active."""
        return self._plan_mode

    @property
    def current_phase(self) -> ExecutionPhase:
        return self._current_phase

    @property
    def last_step_plan(self) -> StepPlan | None:
        return self._last_step_plan

    @property
    def last_verification(self) -> VerificationRecord | None:
        return self._last_verification

    def add_injection_provider(self, provider: DynamicInjectionProvider) -> None:
        """Register an additional dynamic injection provider."""
        self._injection_providers.append(provider)

    async def _collect_injections(self) -> list[DynamicInjection]:
        """Collect dynamic injections from all registered providers."""
        injections: list[DynamicInjection] = []
        for provider in self._injection_providers:
            try:
                result = await provider.get_injections(self._context.history, self)
                injections.extend(result)
            except Exception:
                logger.warning(
                    "injection provider %s failed",
                    type(provider).__name__,
                    exc_info=True,
                )
        return injections

    def _bind_plan_mode_tools(self) -> None:
        """Bind plan mode state to tools that support it."""
        if not isinstance(self._agent.toolset, UstcCodeToolset):
            return

        def checker() -> bool:
            return self._plan_mode

        def path_getter() -> Path | None:
            return self.get_plan_file_path()

        # WriteFile gets both checker and path_getter (for plan file auto-approve)
        from ustc_code.tools.file.write import WriteFile

        write_tool = self._agent.toolset.find("WriteFile")
        if isinstance(write_tool, WriteFile):
            write_tool.bind_plan_mode(checker, path_getter)

        from ustc_code.tools.file.replace import StrReplaceFile

        replace_tool = self._agent.toolset.find("StrReplaceFile")
        if isinstance(replace_tool, StrReplaceFile):
            replace_tool.bind_plan_mode(checker, path_getter)

        from ustc_code.tools.code.replace_symbol import EditSymbol

        for tool_name in ("ReplaceSymbol", "RemoveSymbol"):
            structured_edit_tool = self._agent.toolset.find(tool_name)
            if isinstance(structured_edit_tool, EditSymbol):
                structured_edit_tool.bind_plan_mode(checker, path_getter)

        # ExitPlanMode has a special bind() method
        from ustc_code.tools.plan import ExitPlanMode

        exit_tool = self._agent.toolset.find("ExitPlanMode")
        if isinstance(exit_tool, ExitPlanMode):
            exit_tool.bind(self.toggle_plan_mode, path_getter, checker)

        # EnterPlanMode has a special bind() method
        from ustc_code.tools.plan.enter import EnterPlanMode

        enter_tool = self._agent.toolset.find("EnterPlanMode")
        if isinstance(enter_tool, EnterPlanMode):
            enter_tool.bind(self.toggle_plan_mode, path_getter, checker)

    def _ensure_plan_session_id(self) -> None:
        """Allocate a stable plan session ID on first activation."""
        if self._plan_session_id is None:
            import uuid

            self._plan_session_id = uuid.uuid4().hex
            self._runtime.session.state.plan_session_id = self._plan_session_id
            # Compute and persist slug immediately so the path survives process restarts
            from ustc_code.tools.plan.heroes import get_or_create_slug

            slug = get_or_create_slug(self._plan_session_id)
            self._runtime.session.state.plan_slug = slug
            self._runtime.session.save_state()

    def _set_plan_mode(self, enabled: bool, *, source: Literal["manual", "tool"]) -> bool:
        """Update plan mode state for either manual or tool-driven toggles."""
        if enabled == self._plan_mode:
            return self._plan_mode
        self._plan_mode = enabled
        if enabled:
            self._ensure_plan_session_id()
            self._pending_plan_activation_injection = source == "manual"
        else:
            self._pending_plan_activation_injection = False
            self._plan_session_id = None
            self._runtime.session.state.plan_session_id = None
            self._runtime.session.state.plan_slug = None
        # Persist plan mode to session state so it survives process restarts
        self._runtime.session.state.plan_mode = self._plan_mode
        self._runtime.session.save_state()
        return self._plan_mode

    def get_plan_file_path(self) -> Path | None:
        """Get the plan file path for the current session."""
        if self._plan_session_id is None:
            return None
        from ustc_code.tools.plan.heroes import get_plan_file_path

        return get_plan_file_path(self._plan_session_id)

    def read_current_plan(self) -> str | None:
        """Read the current plan file content."""
        if self._plan_session_id is None:
            return None
        from ustc_code.tools.plan.heroes import read_plan_file

        return read_plan_file(self._plan_session_id)

    def clear_current_plan(self) -> None:
        """Delete the current plan file."""
        path = self.get_plan_file_path()
        if path and path.exists():
            path.unlink()

    async def toggle_plan_mode(self) -> bool:
        """Toggle plan mode on/off. Returns the new state.

        Tools are not hidden/unhidden — instead, each tool checks plan mode
        state at call time and rejects if blocked.
        Periodic reminders are handled by the dynamic injection system.
        """
        return self._set_plan_mode(not self._plan_mode, source="tool")

    async def toggle_plan_mode_from_manual(self) -> bool:
        """Toggle plan mode from UI/manual entry points (slash command, keybinding)."""
        return self._set_plan_mode(not self._plan_mode, source="manual")

    async def set_plan_mode_from_manual(self, enabled: bool) -> bool:
        """Set plan mode to a specific state from UI/manual entry points.

        Unlike toggle, this accepts the desired state directly, avoiding
        race conditions when the caller already knows the target value.
        """
        return self._set_plan_mode(enabled, source="manual")

    def consume_pending_plan_activation_injection(self) -> bool:
        """Consume the next-step activation reminder scheduled by a manual toggle."""
        if not self._plan_mode or not self._pending_plan_activation_injection:
            return False
        self._pending_plan_activation_injection = False
        return True

    @property
    def thinking(self) -> bool | None:
        """Whether thinking mode is enabled."""
        if self._runtime.llm is None:
            return None
        if thinking_effort := self._runtime.llm.chat_provider.thinking_effort:
            return thinking_effort != "off"
        return None

    @property
    def status(self) -> StatusSnapshot:
        token_count = self._context.token_count
        max_size = self._runtime.llm.max_context_size if self._runtime.llm is not None else 0
        return StatusSnapshot(
            context_usage=self._context_usage,
            yolo_enabled=self._approval.is_yolo(),
            plan_mode=self._plan_mode,
            context_tokens=token_count,
            max_context_tokens=max_size,
            mcp_status=self._mcp_status_snapshot(),
        )

    @property
    def agent(self) -> Agent:
        return self._agent

    @property
    def runtime(self) -> Runtime:
        return self._runtime

    @property
    def context(self) -> Context:
        return self._context

    @property
    def _context_usage(self) -> float:
        if self._runtime.llm is not None:
            return self._context.token_count / self._runtime.llm.max_context_size
        return 0.0

    @property
    def wire_file(self) -> WireFile:
        return self._runtime.session.wire_file

    def _mcp_status_snapshot(self):
        if not isinstance(self._agent.toolset, UstcCodeToolset):
            return None
        return self._agent.toolset.mcp_status_snapshot()

    async def start_background_mcp_loading(self) -> bool:
        """Start deferred MCP loading, if any, without exposing toolset internals."""
        if not isinstance(self._agent.toolset, UstcCodeToolset):
            return False
        return await self._agent.toolset.start_deferred_mcp_tool_loading()

    async def wait_for_background_mcp_loading(self) -> None:
        """Wait for any in-flight MCP startup to finish."""
        if not isinstance(self._agent.toolset, UstcCodeToolset):
            return
        await self._agent.toolset.wait_for_mcp_tools()

    async def _checkpoint(self) -> int:
        checkpoint_id = await self._context.checkpoint(self._checkpoint_with_user_message)
        await self._context.write_task_snapshot(checkpoint_id)
        return checkpoint_id

    def steer(self, content: str | list[ContentPart]) -> None:
        """Queue a steer message for injection into the current turn."""
        self._steer_queue.put_nowait(content)

    async def _consume_pending_steers(self) -> bool:
        """Drain the steer queue and inject as follow-up user messages.

        Returns True if any steers were consumed.
        """
        consumed = False
        while not self._steer_queue.empty():
            content = self._steer_queue.get_nowait()
            await self._inject_steer(content)
            wire_send(SteerInput(user_input=content))
            consumed = True
        return consumed

    async def _inject_steer(self, content: str | list[ContentPart]) -> None:
        """Inject a single steer as a regular follow-up user message."""
        parts = cast(
            list[ContentPart],
            [TextPart(text=content)] if isinstance(content, str) else list(content),
        )
        message = Message(role="user", content=parts)
        if self._runtime.llm is None:
            raise LLMNotSet()
        if missing_caps := check_message(message, self._runtime.llm.capabilities):
            raise LLMNotSupported(self._runtime.llm, list(missing_caps))
        await self._context.append_message(message)

    @property
    def available_slash_commands(self) -> list[SlashCommand[Any]]:
        return self._slash_commands

    async def run(self, user_input: str | list[ContentPart]):
        # Refresh OAuth tokens on each turn to avoid idle-time expirations.
        await self._runtime.oauth.ensure_fresh(self._runtime)
        self._active_turn_number += 1
        self._context_scope_policy.begin_turn()
        set_trace_scope(turn_id=self._active_turn_number, step_id=None)

        wire_send(TurnBegin(user_input=user_input))
        await trace_record_async(
            source_role=self._runtime.role,
            category="turn",
            name="started",
            summary="Agent turn started.",
            turn_id=self._active_turn_number,
            payload={"user_input": user_input},
        )
        user_message = Message(role="user", content=user_input)
        text_input = user_message.extract_text(" ").strip()

        if command_call := parse_slash_command_call(text_input):
            command = self._find_slash_command(command_call.name)
            if command is None:
                # this should not happen actually, the shell should have filtered it out
                wire_send(TextPart(text=f'Unknown slash command "/{command_call.name}".'))
            else:
                ret = command.func(self, command_call.args)
                if isinstance(ret, Awaitable):
                    await ret
        elif self._loop_control.max_ralph_iterations != 0:
            runner = FlowRunner.ralph_loop(
                user_message,
                self._loop_control.max_ralph_iterations,
            )
            await runner.run(self, "")
        else:
            await self._turn(user_message)

        wire_send(TurnEnd())
        await trace_record_async(
            source_role=self._runtime.role,
            category="turn",
            name="finished",
            summary="Agent turn finished.",
            turn_id=self._active_turn_number,
        )

    async def _turn(self, user_message: Message) -> TurnOutcome:
        if self._runtime.llm is None:
            raise LLMNotSet()

        if missing_caps := check_message(user_message, self._runtime.llm.capabilities):
            raise LLMNotSupported(self._runtime.llm, list(missing_caps))

        await self._checkpoint()  # this creates the checkpoint 0 on first run
        await self._context.append_message(user_message)
        await self._context.remember_user_request(user_message.extract_text(" ").strip())
        logger.debug("Appended user message to context")
        await self._maybe_run_initial_context_scope(user_message)
        return await self._agent_loop()

    def _build_slash_commands(self) -> list[SlashCommand[Any]]:
        commands: list[SlashCommand[Any]] = list(soul_slash_registry.list_commands())
        seen_names = {cmd.name for cmd in commands}

        for skill in self._runtime.skills.values():
            if skill.type not in ("standard", "flow"):
                continue
            name = f"{SKILL_COMMAND_PREFIX}{skill.name}"
            if name in seen_names:
                logger.warning(
                    "Skipping skill slash command /{name}: name already registered",
                    name=name,
                )
                continue
            commands.append(
                SlashCommand(
                    name=name,
                    func=self._make_skill_runner(skill),
                    description=skill.description or "",
                    aliases=[],
                )
            )
            seen_names.add(name)

        for skill in self._runtime.skills.values():
            if skill.type != "flow":
                continue
            if skill.flow is None:
                logger.warning("Flow skill {name} has no flow; skipping", name=skill.name)
                continue
            command_name = f"{FLOW_COMMAND_PREFIX}{skill.name}"
            if command_name in seen_names:
                logger.warning(
                    "Skipping prompt flow slash command /{name}: name already registered",
                    name=command_name,
                )
                continue
            runner = FlowRunner(skill.flow, name=skill.name)
            commands.append(
                SlashCommand(
                    name=command_name,
                    func=runner.run,
                    description=skill.description or "",
                    aliases=[],
                )
            )
            seen_names.add(command_name)

        return commands

    @staticmethod
    def _index_slash_commands(
        commands: list[SlashCommand[Any]],
    ) -> dict[str, SlashCommand[Any]]:
        indexed: dict[str, SlashCommand[Any]] = {}
        for command in commands:
            indexed[command.name] = command
            for alias in command.aliases:
                indexed[alias] = command
        return indexed

    def _find_slash_command(self, name: str) -> SlashCommand[Any] | None:
        return self._slash_command_map.get(name)

    def _make_skill_runner(
        self, skill: Skill
    ) -> Callable[[UstcCodeSoul, str], None | Awaitable[None]]:
        async def _run_skill(soul: UstcCodeSoul, args: str, *, _skill: Skill = skill) -> None:
            skill_text = await read_skill_text(_skill)
            if skill_text is None:
                wire_send(
                    TextPart(text=f'Failed to load skill "/{SKILL_COMMAND_PREFIX}{_skill.name}".')
                )
                return
            extra = args.strip()
            if extra:
                skill_text = f"{skill_text}\n\nUser request:\n{extra}"
            await soul._turn(Message(role="user", content=skill_text))

        _run_skill.__doc__ = skill.description
        return _run_skill

    async def _agent_loop(self) -> TurnOutcome:
        """The main agent loop for one run."""
        assert self._runtime.llm is not None

        # Discard any stale steers from a previous turn.
        while not self._steer_queue.empty():
            self._steer_queue.get_nowait()

        if isinstance(self._agent.toolset, UstcCodeToolset):
            await self.start_background_mcp_loading()
            loading = bool((snapshot := self._mcp_status_snapshot()) and snapshot.loading)
            if loading:
                wire_send(StatusUpdate(mcp_status=snapshot))
                wire_send(MCPLoadingBegin())
            try:
                await self.wait_for_background_mcp_loading()
            finally:
                if loading:
                    wire_send(StatusUpdate(mcp_status=self._mcp_status_snapshot()))
                    wire_send(MCPLoadingEnd())

        async def _pipe_approval_to_wire():
            while True:
                request = await self._approval.fetch_request()
                # Here we decouple the wire approval request and the soul approval request.
                wire_request = ApprovalRequest(
                    id=request.id,
                    action=request.action,
                    description=request.description,
                    sender=request.sender,
                    tool_call_id=request.tool_call_id,
                    display=request.display,
                )
                wire_send(wire_request)
                # We wait for the request to be resolved over the wire, which means that,
                # for each soul, we will have only one approval request waiting on the wire
                # at a time. However, be aware that subagents (which have their own souls) may
                # also send approval requests to the root wire.
                resp = await wire_request.wait()
                self._approval.resolve_request(request.id, resp)
                wire_send(ApprovalResponse(request_id=request.id, response=resp))

        step_no = 0
        while True:
            step_no += 1
            if step_no > self._max_steps:
                raise MaxStepsReached(self._max_steps)

            wire_send(StepBegin(n=step_no))
            self._active_step_number = step_no
            set_trace_scope(step_id=step_no)
            await trace_record_async(
                source_role=self._runtime.role,
                category="step",
                name="started",
                summary=f"Step {step_no} started.",
                turn_id=self._active_turn_number,
                step_id=step_no,
            )
            approval_task = asyncio.create_task(_pipe_approval_to_wire())
            back_to_the_future: BackToTheFuture | None = None
            step_outcome: StepOutcome | None = None
            try:
                # compact the context if needed
                if should_auto_compact(
                    self._context.token_count,
                    self._runtime.llm.max_context_size,
                    trigger_ratio=self._loop_control.compaction_trigger_ratio,
                    reserved_context_size=self._loop_control.reserved_context_size,
                ):
                    logger.info("Context too long, compacting...")
                    await self.compact_context()

                logger.debug("Beginning step {step_no}", step_no=step_no)
                await self._checkpoint()
                self._denwa_renji.set_n_checkpoints(self._context.n_checkpoints)
                step_outcome = await self._step()
            except BackToTheFuture as e:
                back_to_the_future = e
            except Exception:
                # any other exception should interrupt the step
                wire_send(StepInterrupted())
                await trace_record_async(
                    source_role=self._runtime.role,
                    category="step",
                    name="finished",
                    status="error",
                    summary=f"Step {step_no} interrupted.",
                    turn_id=self._active_turn_number,
                    step_id=step_no,
                )
                # break the agent loop
                raise
            finally:
                approval_task.cancel()  # stop piping approval requests to the wire
                with suppress(asyncio.CancelledError):
                    try:
                        await approval_task
                    except Exception:
                        logger.exception("Approval piping task failed")

            if step_outcome is not None:
                await trace_record_async(
                    source_role=self._runtime.role,
                    category="step",
                    name="finished",
                    status="ok",
                    summary=step_outcome.stop_reason,
                    turn_id=self._active_turn_number,
                    step_id=step_no,
                )
                has_steers = await self._consume_pending_steers()
                if has_steers:
                    continue  # steers injected, force another LLM step
                final_message = (
                    step_outcome.assistant_message
                    if step_outcome.stop_reason == "no_tool_calls"
                    else None
                )
                return TurnOutcome(
                    stop_reason=step_outcome.stop_reason,
                    final_message=final_message,
                    step_count=step_no,
                )

            if back_to_the_future is not None:
                await trace_record_async(
                    source_role=self._runtime.role,
                    category="recovery",
                    name="resumed",
                    summary=f"Recovered to checkpoint {back_to_the_future.checkpoint_id}.",
                    turn_id=self._active_turn_number,
                    step_id=step_no,
                    payload={"checkpoint_id": back_to_the_future.checkpoint_id},
                )
                await self._context.revert_to(back_to_the_future.checkpoint_id)
                await self._checkpoint()
                await self._context.append_message(back_to_the_future.messages)

            await trace_record_async(
                source_role=self._runtime.role,
                category="step",
                name="finished",
                status="continue",
                summary=(
                    "Step yielded control to recovery."
                    if back_to_the_future is not None
                    else "Step requires another iteration."
                ),
                turn_id=self._active_turn_number,
                step_id=step_no,
            )

            # Consume any pending steers between steps
            await self._consume_pending_steers()

    async def _step(self) -> StepOutcome | None:
        """Run a single step and return a stop outcome, or None to continue."""
        # already checked in `run`
        assert self._runtime.llm is not None
        chat_provider = self._runtime.llm.chat_provider

        if self._runtime.role == "root":

            async def _append_notification(view: NotificationView) -> None:
                await self._context.append_message(build_notification_message(view, self._runtime))

            await self._runtime.notifications.deliver_pending(
                "llm",
                limit=4,
                before_claim=self._runtime.background_tasks.reconcile,
                on_notification=_append_notification,
            )

        # Dynamic injection
        injections = await self._collect_injections()
        if injections:
            combined_reminders = "\n".join(system_reminder(inj.content).text for inj in injections)
            await self._context.append_message(
                Message(
                    role="user",
                    content=[TextPart(text=combined_reminders)],
                )
            )

        self._last_decision = await self._run_phase(
            ExecutionPhase.INTENT,
            "Analyze the latest user-visible task.",
            self._analyze_intent,
        )
        self._last_step_plan = await self._run_phase(
            ExecutionPhase.PLAN,
            "Build the next step plan.",
            self._build_step_plan,
        )
        effective_history = self._build_effective_history()
        effective_system_prompt = self._build_effective_system_prompt(self._last_step_plan)

        async def _run_step_once() -> StepResult:
            # run an LLM step (may be interrupted)
            return await kosong.step(
                chat_provider,
                effective_system_prompt,
                self._agent.toolset,
                effective_history,
                on_message_part=wire_send,
                on_tool_result=wire_send,
            )

        @tenacity.retry(
            retry=retry_if_exception(self._is_retryable_error),
            before_sleep=partial(self._retry_log, "step"),
            wait=wait_exponential_jitter(initial=0.3, max=5, jitter=0.5),
            stop=stop_after_attempt(self._loop_control.max_retries_per_step),
            reraise=True,
        )
        async def _kosong_step_with_retry() -> StepResult:
            return await self._run_with_connection_recovery(
                "step",
                _run_step_once,
                chat_provider=chat_provider,
            )

        result = await self._run_phase(
            ExecutionPhase.EXECUTE,
            "Run the language model and collect tool calls.",
            _kosong_step_with_retry,
        )
        logger.debug("Got step result: {result}", result=result)
        status_update = StatusUpdate(
            token_usage=result.usage, message_id=result.id, plan_mode=self._plan_mode
        )
        if result.usage is not None:
            # mark the token count for the context before the step
            await self._context.update_token_count(result.usage.input)
            snap = self.status
            status_update.context_usage = snap.context_usage
            status_update.context_tokens = snap.context_tokens
            status_update.max_context_tokens = snap.max_context_tokens
        wire_send(status_update)
        if result.usage is not None:
            trace_record(
                source_role=self._runtime.role,
                category="usage",
                name="step_tokens",
                summary="Recorded step token usage.",
                turn_id=self._active_turn_number,
                step_id=self._active_step_number,
                payload=result.usage.model_dump(mode="json"),
            )

        # wait for all tool results (may be interrupted)
        plan_mode_before_tools = self._plan_mode
        results = await result.tool_results()
        logger.debug("Got tool results: {results}", results=results)

        # If a tool (EnterPlanMode/ExitPlanMode) changed plan mode during execution,
        # send a corrected StatusUpdate so the client sees the up-to-date state.
        if self._plan_mode != plan_mode_before_tools:
            wire_send(StatusUpdate(plan_mode=self._plan_mode))

        self._last_observation = await self._run_phase(
            ExecutionPhase.OBSERVE,
            "Record the step result in context.",
            lambda: self._observe_step_result(result, results),
        )
        await self._maybe_run_context_scope(result, results)
        self._last_verification = await self._run_phase(
            ExecutionPhase.VERIFY,
            "Decide whether the step is complete or needs another iteration.",
            lambda: self._verify_step_result(result, results),
        )
        if self._last_verification is not None:
            await self._context.remember_step_outcome(
                goal=self._last_step_plan.goal if self._last_step_plan is not None else "",
                verification_summary=self._last_verification.summary,
                follow_up=self._last_verification.follow_up,
                verification_outcome=self._last_verification.outcome,
            )
            if self._last_verification.outcome != "completed":
                await trace_record_async(
                    source_role=self._runtime.role,
                    category="verification",
                    name="failed",
                    status=self._last_verification.outcome,
                    summary=self._last_verification.summary,
                    turn_id=self._active_turn_number,
                    step_id=self._active_step_number,
                    payload={
                        "follow_up": self._last_verification.follow_up,
                        "checks": self._last_verification.checks,
                    },
                )

        # handle pending D-Mail
        if dmail := self._denwa_renji.fetch_pending_dmail():
            assert dmail.checkpoint_id >= 0, "DenwaRenji guarantees checkpoint_id >= 0"
            assert dmail.checkpoint_id < self._context.n_checkpoints, (
                "DenwaRenji guarantees checkpoint_id < n_checkpoints"
            )
            # raise to let the main loop take us back to the future
            raise BackToTheFuture(
                dmail.checkpoint_id,
                [
                    Message(
                        role="user",
                        content=[
                            system(
                                "You just got a D-Mail from your future self. "
                                "It is likely that your future self has already done "
                                "something in the current working directory. Please read "
                                "the D-Mail and decide what to do next. You MUST NEVER "
                                "mention to the user about this information. "
                                f"D-Mail content:\n\n{dmail.message.strip()}"
                            )
                        ],
                    )
                ],
            )

        return await self._run_phase(
            ExecutionPhase.FINALIZE,
            "Finalize the step outcome.",
            lambda: self._finalize_step_outcome(result, self._last_verification),
        )

    async def _run_phase(
        self,
        phase: ExecutionPhase,
        summary: str,
        operation: Callable[[], Awaitable[T]],
    ) -> T:
        self._current_phase = phase
        step_number = self._active_step_number if self._active_step_number > 0 else 1
        wire_send(
            ExecutionPhaseBegin(
                phase=phase.value,
                step=step_number,
                summary=summary,
            )
        )
        trace_record(
            source_role=self._runtime.role,
            category="phase",
            name="started",
            summary=summary,
            turn_id=self._active_turn_number,
            step_id=step_number,
            payload={"phase": phase.value},
        )
        try:
            result = await operation()
        except Exception:
            wire_send(
                ExecutionPhaseEnd(
                    phase=phase.value,
                    step=step_number,
                    outcome="error",
                )
            )
            trace_record(
                source_role=self._runtime.role,
                category="phase",
                name="finished",
                status="error",
                summary=summary,
                turn_id=self._active_turn_number,
                step_id=step_number,
                payload={"phase": phase.value},
            )
            raise
        wire_send(
            ExecutionPhaseEnd(
                phase=phase.value,
                step=step_number,
                outcome="ok",
                summary=self._phase_completion_summary(result),
            )
        )
        trace_record(
            source_role=self._runtime.role,
            category="phase",
            name="finished",
            status="ok",
            summary=self._phase_completion_summary(result),
            turn_id=self._active_turn_number,
            step_id=step_number,
            payload={"phase": phase.value},
        )
        return result

    def _latest_user_text(self) -> str:
        for message in reversed(self._context.history):
            if message.role == "user":
                if is_system_reminder_message(message):
                    continue
                return message.extract_text(" ").strip()
        return ""

    def _build_effective_history(self) -> Sequence[Message]:
        return normalize_history(self._context.history)

    def _build_effective_system_prompt(self, plan: StepPlan | None) -> str:
        if plan is None:
            return self._agent.system_prompt
        return (
            f"{self._agent.system_prompt}\n\n"
            "<execution-plan>\n"
            f"{step_plan_prompt(plan)}\n"
            "</execution-plan>"
        )

    @staticmethod
    def _phase_completion_summary(result: object) -> str:
        if isinstance(result, VerificationRecord | DecisionRecord):
            return result.summary
        if isinstance(result, StepPlan):
            return result.goal
        return ""

    @staticmethod
    def _suggest_tools_for_text(text: str) -> list[str]:
        lower = text.lower()
        suggested: list[str] = []

        def add(*tool_names: str) -> None:
            for tool_name in tool_names:
                if tool_name not in suggested:
                    suggested.append(tool_name)

        if any(keyword in lower for keyword in ("read", "inspect", "understand", "analyze")):
            add("ReadFile", "Grep")
        if any(keyword in lower for keyword in ("file", ".py", ".ts", ".md", "path", "directory")):
            add("Glob", "ReadFile")
        if any(keyword in lower for keyword in ("search", "find", "where")):
            add("Grep", "Glob")
        if any(keyword in lower for keyword in ("write", "edit", "modify", "change", "update")):
            add("ReadFile", "StrReplaceFile", "WriteFile")
        if any(keyword in lower for keyword in ("fix", "bug", "refactor", "implement")):
            add("ReadFile", "Grep", "StrReplaceFile")
        if any(keyword in lower for keyword in ("command", "terminal", "shell", "run")):
            add("Shell")
        if any(
            keyword in lower for keyword in ("web", "latest", "online", "search the web", "url")
        ):
            add("SearchWeb", "FetchURL")

        return suggested[:4]

    async def _analyze_intent(self) -> DecisionRecord:
        latest_user_text = self._latest_user_text()
        summary = latest_user_text or "Continue with the current task context."
        return DecisionRecord(
            phase=ExecutionPhase.INTENT,
            summary=summary,
            chosen_action="analyze_request",
            rationale="Derived from the latest user-visible task context.",
        )

    async def _build_step_plan(self) -> StepPlan:
        latest_user_text = self._latest_user_text()
        goal = latest_user_text or "Continue the current task."
        selected_tools = self._suggest_tools_for_text(goal)
        return StepPlan(
            goal=goal,
            selected_tools=selected_tools,
            reasoning_summary=(
                "Use the current context to choose the next action and verify whether more work "
                "remains after the step completes."
            ),
            success_criteria=[
                "Either produce a final assistant response or identify the next required action."
            ],
            risk_level="low",
        )

    async def _observe_step_result(
        self, result: StepResult, tool_results: list[ToolResult]
    ) -> DecisionRecord:
        # Shield context mutation from interruption just like the original implementation.
        await asyncio.shield(self._grow_context(result, tool_results))
        summary = (
            f"Assistant produced {len(result.tool_calls)} tool call(s)."
            if result.tool_calls
            else "Assistant produced a response without tool calls."
        )
        return DecisionRecord(
            phase=ExecutionPhase.OBSERVE,
            summary=summary,
            chosen_action="record_step_result",
            rationale="Observation is derived from the latest model output and tool results.",
        )

    async def _verify_step_result(
        self,
        result: StepResult,
        tool_results: list[ToolResult],
    ) -> VerificationRecord:
        rejected = any(
            isinstance(tool_result.return_value, ToolRejectedError) for tool_result in tool_results
        )
        if rejected:
            return VerificationRecord(
                checks=["Tool approvals accepted"],
                summary="A tool call was rejected, so the agent must switch approach or wait.",
                satisfied=False,
                follow_up="Wait for new user guidance or choose a safer next action.",
                outcome="tool_rejected",
            )
        if result.tool_calls:
            return VerificationRecord(
                checks=["Outstanding tool work completed"],
                summary="Tool output is ready; another step is needed to respond to the user.",
                satisfied=False,
                follow_up="Continue to the next step with the new tool outputs in context.",
                outcome="continue",
            )
        return VerificationRecord(
            checks=["No further tool calls are required"],
            summary="No more tool calls are needed; the assistant can finish this turn.",
            satisfied=True,
            follow_up="Return the assistant message as the step outcome.",
            outcome="completed",
        )

    async def _finalize_step_outcome(
        self,
        result: StepResult,
        verification: VerificationRecord | None,
    ) -> StepOutcome | None:
        if verification is None:
            return None
        if verification.outcome == "tool_rejected":
            return StepOutcome(stop_reason="tool_rejected", assistant_message=result.message)
        if verification.outcome == "continue":
            return None
        return StepOutcome(stop_reason="no_tool_calls", assistant_message=result.message)

    async def _maybe_run_context_scope(
        self,
        result: StepResult,
        tool_results: list[ToolResult],
    ) -> None:
        """Fold a prolonged root investigation into one isolated, evidence-backed handoff."""
        if not self._loop_control.context_scope_enabled or self._is_context_scope:
            return
        if self._runtime.role != "root":
            return

        goal = self._last_step_plan.goal if self._last_step_plan is not None else ""
        request = self._context_scope_policy.observe_step(
            goal=goal,
            tool_calls=result.tool_calls,
            tool_results=tool_results,
        )
        if request is None:
            return

        trace_record(
            source_role=self._runtime.role,
            category="context_scope",
            name="started",
            summary=request.task,
            turn_id=self._active_turn_number,
            step_id=self._active_step_number,
            payload={"trigger": request.trigger},
        )
        scope_result = await self._context_scope_runner.run(self._agent, request)
        await self._context.append_message(scope_result_to_message(scope_result))

    async def _maybe_run_initial_context_scope(self, user_message: Message) -> None:
        if not self._loop_control.context_scope_enabled or self._is_context_scope:
            return
        if self._runtime.role != "root":
            return
        request = self._context_scope_policy.initial_request(user_message.extract_text(" ").strip())
        if request is None:
            return
        trace_record(
            source_role=self._runtime.role,
            category="context_scope",
            name="started",
            summary=request.task,
            turn_id=self._active_turn_number,
            payload={"trigger": request.trigger},
        )
        scope_result = await self._context_scope_runner.run(self._agent, request)
        await self._context.append_message(scope_result_to_message(scope_result))

    async def _grow_context(self, result: StepResult, tool_results: list[ToolResult]):
        logger.debug("Growing context with result: {result}", result=result)

        assert self._runtime.llm is not None
        tool_messages = [tool_result_to_message(tr) for tr in tool_results]
        for tm in tool_messages:
            if missing_caps := check_message(tm, self._runtime.llm.capabilities):
                logger.warning(
                    "Tool result message requires unsupported capabilities: {caps}",
                    caps=missing_caps,
                )
                raise LLMNotSupported(self._runtime.llm, list(missing_caps))

        await self._context.append_message(result.message)
        if result.usage is not None:
            await self._context.update_token_count(result.usage.total)

        logger.debug(
            "Appending tool messages to context: {tool_messages}", tool_messages=tool_messages
        )
        await self._context.append_message(tool_messages)
        await self._context.remember_tool_artifacts(
            result.tool_calls,
            tool_results,
            step=self._active_step_number if self._active_step_number > 0 else 1,
        )
        # token count of tool results are not available yet

    async def compact_context(self, custom_instruction: str = "") -> None:
        """
        Compact the context.

        Raises:
            LLMNotSet: When the LLM is not set.
            ChatProviderError: When the chat provider returns an error.
        """

        chat_provider = self._runtime.llm.chat_provider if self._runtime.llm is not None else None

        async def _run_compaction_once() -> CompactionResult:
            if self._runtime.llm is None:
                raise LLMNotSet()
            return await self._compaction.compact(
                self._context.history, self._runtime.llm, custom_instruction=custom_instruction
            )

        @tenacity.retry(
            retry=retry_if_exception(self._is_retryable_error),
            before_sleep=partial(self._retry_log, "compaction"),
            wait=wait_exponential_jitter(initial=0.3, max=5, jitter=0.5),
            stop=stop_after_attempt(self._loop_control.max_retries_per_step),
            reraise=True,
        )
        async def _compact_with_retry() -> CompactionResult:
            return await self._run_with_connection_recovery(
                "compaction",
                _run_compaction_once,
                chat_provider=chat_provider,
            )

        wire_send(CompactionBegin())
        await trace_record_async(
            source_role=self._runtime.role,
            category="compaction",
            name="started",
            summary="Context compaction started.",
            turn_id=self._active_turn_number,
            step_id=self._active_step_number or None,
        )
        compaction_result = await _compact_with_retry()
        await self._context.remember_exact_context(compaction_result.exact_context)
        await self._context.clear(preserve_memory=True)
        await self._context.write_system_prompt(self._agent.system_prompt)
        await self._checkpoint()
        await self._context.append_message(compaction_result.messages)
        if compaction_result.memory_summary is not None:
            await self._context.apply_compaction_summary(compaction_result.memory_summary)
        estimated_token_count = compaction_result.estimated_token_count

        if self._runtime.role == "root":
            active_task_snapshot = build_active_task_snapshot(self._runtime.background_tasks)
            if active_task_snapshot is not None:
                active_task_message = Message(
                    role="user",
                    content=[
                        system(
                            "The following background tasks are still active after compaction. "
                            "Use TaskList if you need to re-enumerate them later."
                        ),
                        TextPart(text=active_task_snapshot),
                    ],
                )
                await self._context.append_message(active_task_message)
                estimated_token_count += estimate_text_tokens([active_task_message])

        # Estimate token count so context_usage is not reported as 0%
        await self._context.update_token_count(estimated_token_count)
        await self._context.write_task_snapshot(max(self._context.n_checkpoints - 1, 0))

        wire_send(CompactionEnd())
        await trace_record_async(
            source_role=self._runtime.role,
            category="compaction",
            name="finished",
            summary="Context compaction finished.",
            turn_id=self._active_turn_number,
            step_id=self._active_step_number or None,
            payload={
                "estimated_token_count": estimated_token_count,
                "preserved_messages": len(compaction_result.messages),
                "has_memory_summary": compaction_result.memory_summary is not None,
            },
        )

    @staticmethod
    def _is_retryable_error(exception: BaseException) -> bool:
        if isinstance(exception, (APIConnectionError, APITimeoutError)):
            return not bool(getattr(exception, "_ustc_code_recovery_exhausted", False))
        if isinstance(exception, APIEmptyResponseError):
            return True
        return isinstance(exception, APIStatusError) and exception.status_code in (
            429,  # Too Many Requests
            500,  # Internal Server Error
            502,  # Bad Gateway
            503,  # Service Unavailable
        )

    async def _run_with_connection_recovery(
        self,
        name: str,
        operation: Callable[[], Awaitable[Any]],
        *,
        chat_provider: object | None = None,
    ) -> Any:
        try:
            return await operation()
        except (APIConnectionError, APITimeoutError) as error:
            if not isinstance(chat_provider, RetryableChatProvider):
                raise
            try:
                recovered = chat_provider.on_retryable_error(error)
            except Exception:
                logger.exception(
                    "Failed to recover chat provider during {name} after {error_type}.",
                    name=name,
                    error_type=type(error).__name__,
                )
                raise
            if not recovered:
                raise
            logger.info(
                "Recovered chat provider during {name} after {error_type}; retrying once.",
                name=name,
                error_type=type(error).__name__,
            )
            try:
                return await operation()
            except (APIConnectionError, APITimeoutError) as second_error:
                second_error._ustc_code_recovery_exhausted = True  # type: ignore[attr-defined]
                raise

    @staticmethod
    def _retry_log(name: str, retry_state: RetryCallState):
        logger.info(
            "Retrying {name} for the {n} time. Waiting {sleep} seconds.",
            name=name,
            n=retry_state.attempt_number,
            sleep=retry_state.next_action.sleep
            if retry_state.next_action is not None
            else "unknown",
        )


class BackToTheFuture(Exception):
    """
    Raise when we need to revert the context to a previous checkpoint.
    The main agent loop should catch this exception and handle it.
    """

    def __init__(self, checkpoint_id: int, messages: Sequence[Message]):
        self.checkpoint_id = checkpoint_id
        self.messages = messages


class FlowRunner:
    def __init__(
        self,
        flow: Flow,
        *,
        name: str | None = None,
        max_moves: int = DEFAULT_MAX_FLOW_MOVES,
    ) -> None:
        self._flow = flow
        self._name = name
        self._max_moves = max_moves

    @staticmethod
    def ralph_loop(
        user_message: Message,
        max_ralph_iterations: int,
    ) -> FlowRunner:
        prompt_content = list(user_message.content)
        prompt_text = Message(role="user", content=prompt_content).extract_text(" ").strip()
        total_runs = max_ralph_iterations + 1
        if max_ralph_iterations < 0:
            total_runs = 1000000000000000  # effectively infinite

        nodes: dict[str, FlowNode] = {
            "BEGIN": FlowNode(id="BEGIN", label="BEGIN", kind="begin"),
            "END": FlowNode(id="END", label="END", kind="end"),
        }
        outgoing: dict[str, list[FlowEdge]] = {"BEGIN": [], "END": []}

        nodes["R1"] = FlowNode(id="R1", label=prompt_content, kind="task")
        nodes["R2"] = FlowNode(
            id="R2",
            label=(
                f"{prompt_text}. (You are running in an automated loop where the same "
                "prompt is fed repeatedly. Only choose STOP when the task is fully complete. "
                "Including it will stop further iterations. If you are not 100% sure, "
                "choose CONTINUE.)"
            ).strip(),
            kind="decision",
        )
        outgoing["R1"] = []
        outgoing["R2"] = []

        outgoing["BEGIN"].append(FlowEdge(src="BEGIN", dst="R1", label=None))
        outgoing["R1"].append(FlowEdge(src="R1", dst="R2", label=None))
        outgoing["R2"].append(FlowEdge(src="R2", dst="R2", label="CONTINUE"))
        outgoing["R2"].append(FlowEdge(src="R2", dst="END", label="STOP"))

        flow = Flow(nodes=nodes, outgoing=outgoing, begin_id="BEGIN", end_id="END")
        max_moves = total_runs
        return FlowRunner(flow, max_moves=max_moves)

    async def run(self, soul: UstcCodeSoul, args: str) -> None:
        if args.strip():
            command = f"/{FLOW_COMMAND_PREFIX}{self._name}" if self._name else "/flow"
            logger.warning("Agent flow {command} ignores args: {args}", command=command, args=args)
            return

        current_id = self._flow.begin_id
        moves = 0
        total_steps = 0
        while True:
            node = self._flow.nodes[current_id]
            edges = self._flow.outgoing.get(current_id, [])

            if node.kind == "end":
                logger.info("Agent flow reached END node {node_id}", node_id=current_id)
                return

            if node.kind == "begin":
                if not edges:
                    logger.error(
                        'Agent flow BEGIN node "{node_id}" has no outgoing edges; stopping.',
                        node_id=node.id,
                    )
                    return
                current_id = edges[0].dst
                continue

            if moves >= self._max_moves:
                raise MaxStepsReached(total_steps)
            next_id, steps_used = await self._execute_flow_node(soul, node, edges)
            total_steps += steps_used
            if next_id is None:
                return
            moves += 1
            current_id = next_id

    async def _execute_flow_node(
        self,
        soul: UstcCodeSoul,
        node: FlowNode,
        edges: list[FlowEdge],
    ) -> tuple[str | None, int]:
        if not edges:
            logger.error(
                'Agent flow node "{node_id}" has no outgoing edges; stopping.',
                node_id=node.id,
            )
            return None, 0

        base_prompt = self._build_flow_prompt(node, edges)
        prompt = base_prompt
        steps_used = 0
        while True:
            result = await self._flow_turn(soul, prompt)
            steps_used += result.step_count
            if result.stop_reason == "tool_rejected":
                logger.error("Agent flow stopped after tool rejection.")
                return None, steps_used

            if node.kind != "decision":
                return edges[0].dst, steps_used

            choice = (
                parse_choice(result.final_message.extract_text(" "))
                if result.final_message
                else None
            )
            next_id = self._match_flow_edge(edges, choice)
            if next_id is not None:
                return next_id, steps_used

            options = ", ".join(edge.label or "" for edge in edges)
            logger.warning(
                "Agent flow invalid choice. Got: {choice}. Available: {options}.",
                choice=choice or "<missing>",
                options=options,
            )
            prompt = (
                f"{base_prompt}\n\n"
                "Your last response did not include a valid choice. "
                "Reply with one of the choices using <choice>...</choice>."
            )

    @staticmethod
    def _build_flow_prompt(node: FlowNode, edges: list[FlowEdge]) -> str | list[ContentPart]:
        if node.kind != "decision":
            return node.label

        if not isinstance(node.label, str):
            label_text = Message(role="user", content=node.label).extract_text(" ")
        else:
            label_text = node.label
        choices = [edge.label for edge in edges if edge.label]
        lines = [
            label_text,
            "",
            "Available branches:",
            *(f"- {choice}" for choice in choices),
            "",
            "Reply with a choice using <choice>...</choice>.",
        ]
        return "\n".join(lines)

    @staticmethod
    def _match_flow_edge(edges: list[FlowEdge], choice: str | None) -> str | None:
        if not choice:
            return None
        for edge in edges:
            if edge.label == choice:
                return edge.dst
        return None

    @staticmethod
    async def _flow_turn(
        soul: UstcCodeSoul,
        prompt: str | list[ContentPart],
    ) -> TurnOutcome:
        wire_send(TurnBegin(user_input=prompt))
        res = await soul._turn(Message(role="user", content=prompt))  # type: ignore[reportPrivateUsage]
        wire_send(TurnEnd())
        return res
