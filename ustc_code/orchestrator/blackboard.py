from __future__ import annotations

from pathlib import Path

import aiofiles

from ustc_code.orchestrator.models import BlackboardEntry


class BlackboardStore:
    def __init__(self, session_dir: Path) -> None:
        self._file = session_dir / "blackboard.jsonl"

    @property
    def path(self) -> Path:
        return self._file

    async def append(self, entry: BlackboardEntry) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(self._file, "a", encoding="utf-8") as f:
            await f.write(entry.model_dump_json() + "\n")

    async def read_all(self) -> list[BlackboardEntry]:
        if not self._file.exists():
            return []
        entries: list[BlackboardEntry] = []
        async with aiofiles.open(self._file, encoding="utf-8") as f:
            async for line in f:
                if line.strip():
                    entries.append(BlackboardEntry.model_validate_json(line))
        return entries

    async def render_recent_summary(self, limit: int = 6) -> str:
        entries = await self.read_all()
        if not entries:
            return "No blackboard entries recorded yet."
        lines: list[str] = []
        for entry in entries[-limit:]:
            label = f"{entry.role}:{entry.kind}"
            if entry.subtask_id:
                label += f"#{entry.subtask_id}"
            lines.append(f"- {label} {entry.summary}")
        return "\n".join(lines)
