from __future__ import annotations

import json

from kosong.tooling import ToolOk

from ustc_code.orchestrator.subagent import SubAgentSpec
from ustc_code.tools.multiagent.delegate import Delegate


async def test_delegate_returns_a_structured_failure_for_an_unknown_model(delegate_tool: Delegate):
    result = await delegate_tool(
        SubAgentSpec(instruction="Inspect the parser", model="cheap-coder")
    )

    assert isinstance(result, ToolOk)
    payload = json.loads(result.output)
    assert payload == {
        "status": "failed",
        "summary": "Unknown subagent model key: cheap-coder",
        "artifacts": [],
        "evidence": [],
        "recommended_next_action": None,
    }
