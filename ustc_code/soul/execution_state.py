from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class ExecutionPhase(StrEnum):
    INTENT = "intent"
    PLAN = "plan"
    EXECUTE = "execute"
    OBSERVE = "observe"
    VERIFY = "verify"
    FINALIZE = "finalize"


class StepPlan(BaseModel):
    goal: str
    selected_tools: list[str] = Field(default_factory=list)
    reasoning_summary: str
    success_criteria: list[str] = Field(default_factory=list)
    risk_level: Literal["low", "medium", "high"] = "low"


class DecisionRecord(BaseModel):
    phase: ExecutionPhase
    summary: str
    chosen_action: str = ""
    rationale: str = ""


class VerificationRecord(BaseModel):
    checks: list[str] = Field(default_factory=list)
    summary: str
    satisfied: bool = False
    follow_up: str = ""
    outcome: Literal["continue", "tool_rejected", "completed"] = "continue"
