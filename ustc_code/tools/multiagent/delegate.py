from pathlib import Path

from kosong.tooling import CallableTool2, ToolOk, ToolReturnValue

from ustc_code.orchestrator import BlackboardEntry, BlackboardStore
from ustc_code.orchestrator.subagent import SubAgentRunner, SubAgentSpec
from ustc_code.soul.agent import Runtime
from ustc_code.soul.toolset import UstcCodeToolset, get_current_tool_call_or_none
from ustc_code.tools.utils import load_desc


class Delegate(CallableTool2[SubAgentSpec]):
    """Create an isolated subagent from one explicit capability bundle."""

    name: str = "Delegate"
    description: str = load_desc(Path(__file__).parent / "delegate.md")
    params: type[SubAgentSpec] = SubAgentSpec

    def __init__(self, toolset: UstcCodeToolset, runtime: Runtime) -> None:
        super().__init__()
        self._runner = SubAgentRunner(runtime, toolset)
        self._blackboard = BlackboardStore(runtime.session.dir)

    async def __call__(self, params: SubAgentSpec) -> ToolReturnValue:
        current_tool_call = get_current_tool_call_or_none()
        task_tool_call_id = current_tool_call.id if current_tool_call is not None else "delegate"
        result = await self._runner.run(params, task_tool_call_id=task_tool_call_id)
        await self._blackboard.append(
            BlackboardEntry(
                role="worker",
                kind="result",
                title=params.instruction[:80],
                summary=result.summary[:300],
                payload={"spec": params.model_dump(), "result": result.model_dump()},
            )
        )
        return ToolOk(output=result.model_dump_json(), message=f"Subagent {result.status}.")
