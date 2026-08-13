from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field


class TraceEvent(BaseModel):
    ts: float = Field(default_factory=time.time)
    session_id: str
    run_id: str = ""
    source_role: str
    category: str
    name: str
    status: str = "ok"
    summary: str = ""
    turn_id: int | None = None
    step_id: int | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
