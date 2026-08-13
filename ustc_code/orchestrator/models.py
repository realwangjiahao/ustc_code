from __future__ import annotations

import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

type OrchestrationRole = Literal["planner", "worker", "reviewer"]
type BlackboardKind = Literal["plan", "result", "review", "note"]


class SubTask(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8])
    title: str
    objective: str
    prompt: str
    acceptance_criteria: list[str] = Field(default_factory=list)
    review_focus: list[str] = Field(default_factory=list)


class SubTaskResult(BaseModel):
    subtask_id: str
    status: Literal["completed", "partial", "failed"] = "completed"
    summary: str
    changed_files: list[str] = Field(default_factory=list)
    deliverables: list[str] = Field(default_factory=list)


class ReviewVerdict(BaseModel):
    subtask_id: str
    verdict: Literal["approved", "needs_revision"] = "approved"
    summary: str
    missing_items: list[str] = Field(default_factory=list)
    follow_up: str = ""


class BlackboardEntry(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    role: OrchestrationRole
    kind: BlackboardKind
    title: str
    summary: str
    subtask_id: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: float = Field(default_factory=time.time)
