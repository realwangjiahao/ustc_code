from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import aiofiles

from ustc_code.trace.models import TraceEvent


class TraceStore:
    def __init__(self, session_dir: Path, session_id: str) -> None:
        self._file = session_dir / "trace.jsonl"
        self._session_id = session_id
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._file

    async def append(self, event: TraceEvent) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        async with self._lock:
            async with aiofiles.open(self._file, "a", encoding="utf-8") as f:
                await f.write(event.model_dump_json() + "\n")

    async def record(
        self,
        *,
        run_id: str = "",
        source_role: str,
        category: str,
        name: str,
        status: str = "ok",
        summary: str = "",
        turn_id: int | None = None,
        step_id: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        await self.append(
            TraceEvent(
                session_id=self._session_id,
                run_id=run_id,
                source_role=source_role,
                category=category,
                name=name,
                status=status,
                summary=summary,
                turn_id=turn_id,
                step_id=step_id,
                payload=payload or {},
            )
        )

    def record_nowait(
        self,
        *,
        run_id: str = "",
        source_role: str,
        category: str,
        name: str,
        status: str = "ok",
        summary: str = "",
        turn_id: int | None = None,
        step_id: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(
            self.record(
                run_id=run_id,
                source_role=source_role,
                category=category,
                name=name,
                status=status,
                summary=summary,
                turn_id=turn_id,
                step_id=step_id,
                payload=payload,
            )
        )
