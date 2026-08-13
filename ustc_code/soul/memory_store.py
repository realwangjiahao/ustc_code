from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

import aiofiles
import aiofiles.os
from kosong.message import ToolCall
from kosong.tooling import ToolResult
from pydantic import BaseModel, Field, ValidationError

from ustc_code.utils.io import atomic_json_write
from ustc_code.utils.logging import logger


class WorkingMemory(BaseModel):
    task_goal: str = ""
    last_user_request: str = ""
    executed_actions: list[str] = Field(default_factory=list)
    modified_files: list[str] = Field(default_factory=list)
    pending_verifications: list[str] = Field(default_factory=list)
    unresolved_risks: list[str] = Field(default_factory=list)
    last_updated_at: float = 0.0


class ArtifactRecord(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    kind: Literal["file_write", "file_edit", "shell", "search", "fetch", "other"] = "other"
    title: str
    summary: str
    files: list[str] = Field(default_factory=list)
    step: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: float = Field(default_factory=time.time)


ExactContextKind = Literal["error", "assertion", "signature", "diff", "test"]


class ExactContextItem(BaseModel):
    """Verbatim coding evidence that must survive semantic compaction."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    kind: ExactContextKind
    content: str
    created_at: float = Field(default_factory=time.time)


class TaskSnapshot(BaseModel):
    checkpoint_id: int
    token_count: int
    working_memory: WorkingMemory
    recent_artifact_ids: list[str] = Field(default_factory=list)
    created_at: float = Field(default_factory=time.time)


class StructuredCompactionSummary(BaseModel):
    task_goal: str
    summary: str
    executed_actions: list[str] = Field(default_factory=list)
    modified_files: list[str] = Field(default_factory=list)
    pending_verifications: list[str] = Field(default_factory=list)
    unresolved_risks: list[str] = Field(default_factory=list)


class MemoryStore:
    def __init__(self, session_dir: Path) -> None:
        self._session_dir = session_dir
        self._working_memory_file = session_dir / "working_memory.json"
        self._artifacts_file = session_dir / "artifacts.jsonl"
        self._exact_context_file = session_dir / "exact_context.jsonl"
        self._task_snapshot_file = session_dir / "task_snapshot.json"
        self._working_memory = WorkingMemory()
        self._artifacts: list[ArtifactRecord] = []
        self._exact_context: list[ExactContextItem] = []
        self._task_snapshot: TaskSnapshot | None = None

    @property
    def working_memory(self) -> WorkingMemory:
        return self._working_memory

    @property
    def artifacts(self) -> list[ArtifactRecord]:
        return self._artifacts

    @property
    def exact_context(self) -> list[ExactContextItem]:
        return self._exact_context

    @property
    def task_snapshot(self) -> TaskSnapshot | None:
        return self._task_snapshot

    async def restore(self) -> None:
        self._working_memory = WorkingMemory()
        self._artifacts = []
        self._exact_context = []
        self._task_snapshot = None
        if self._working_memory_file.exists():
            async with aiofiles.open(self._working_memory_file, encoding="utf-8") as f:
                raw = await f.read()
            if raw.strip():
                try:
                    self._working_memory = WorkingMemory.model_validate_json(raw)
                except ValidationError:
                    logger.warning(
                        "Ignoring corrupted working memory: {path}", path=self._working_memory_file
                    )
        if self._artifacts_file.exists():
            async with aiofiles.open(self._artifacts_file, encoding="utf-8") as f:
                async for line in f:
                    if line.strip():
                        try:
                            self._artifacts.append(ArtifactRecord.model_validate_json(line))
                        except ValidationError:
                            logger.warning(
                                "Ignoring corrupted artifact record: {path}",
                                path=self._artifacts_file,
                            )
        if self._exact_context_file.exists():
            async with aiofiles.open(self._exact_context_file, encoding="utf-8") as f:
                async for line in f:
                    if line.strip():
                        try:
                            self._exact_context.append(ExactContextItem.model_validate_json(line))
                        except ValidationError:
                            logger.warning(
                                "Ignoring corrupted exact context record: {path}",
                                path=self._exact_context_file,
                            )
        if self._task_snapshot_file.exists():
            async with aiofiles.open(self._task_snapshot_file, encoding="utf-8") as f:
                raw = await f.read()
            if raw.strip():
                try:
                    self._task_snapshot = TaskSnapshot.model_validate_json(raw)
                except ValidationError:
                    logger.warning(
                        "Ignoring corrupted task snapshot: {path}", path=self._task_snapshot_file
                    )

    async def clear(self) -> None:
        self._working_memory = WorkingMemory()
        self._artifacts = []
        self._exact_context = []
        self._task_snapshot = None
        for path in (
            self._working_memory_file,
            self._artifacts_file,
            self._exact_context_file,
            self._task_snapshot_file,
        ):
            if path.exists():
                await aiofiles.os.remove(path)

    async def remember_user_request(self, text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        self._working_memory.task_goal = cleaned
        self._working_memory.last_user_request = cleaned
        self._working_memory.last_updated_at = time.time()
        await self._flush_working_memory()

    async def append_artifacts(
        self,
        tool_calls: list[ToolCall],
        tool_results: list[ToolResult],
        *,
        step: int,
    ) -> list[ArtifactRecord]:
        tool_name_by_id = {tool_call.id: tool_call.function.name for tool_call in tool_calls}
        tool_args_by_id = {
            tool_call.id: self._load_tool_arguments(tool_call) for tool_call in tool_calls
        }
        created: list[ArtifactRecord] = []
        for tool_result in tool_results:
            tool_name = tool_name_by_id.get(tool_result.tool_call_id, "unknown")
            tool_args = tool_args_by_id.get(tool_result.tool_call_id, {})
            artifact = self._artifact_from_result(
                tool_name,
                tool_args,
                tool_result,
                step=step,
            )
            if artifact is None:
                continue
            created.append(artifact)
            self._artifacts.append(artifact)

        if created:
            async with aiofiles.open(self._artifacts_file, "a", encoding="utf-8") as f:
                for artifact in created:
                    await f.write(artifact.model_dump_json() + "\n")
            modified_files = set(self._working_memory.modified_files)
            for artifact in created:
                modified_files.update(artifact.files)
            self._working_memory.modified_files = sorted(modified_files)
            self._working_memory.last_updated_at = time.time()
            await self._flush_working_memory()

        return created

    async def append_exact_context(
        self, items: Iterable[ExactContextItem]
    ) -> list[ExactContextItem]:
        """Persist new verbatim evidence, retaining the newest copy of each item."""
        created: list[ExactContextItem] = []
        known = {(item.kind, item.content) for item in self._exact_context}
        for item in items:
            cleaned = item.content.strip()
            key = (item.kind, cleaned)
            if not cleaned or key in known:
                continue
            normalized = item.model_copy(update={"content": cleaned})
            created.append(normalized)
            self._exact_context.append(normalized)
            known.add(key)

        if created:
            async with aiofiles.open(self._exact_context_file, "a", encoding="utf-8") as f:
                for item in created:
                    await f.write(item.model_dump_json() + "\n")
        return created

    async def update_after_step(
        self,
        *,
        goal: str,
        verification_summary: str,
        follow_up: str,
        verification_outcome: Literal["continue", "tool_rejected", "completed"],
    ) -> None:
        cleaned_goal = goal.strip()
        if cleaned_goal:
            self._working_memory.task_goal = cleaned_goal
            self._append_unique(self._working_memory.executed_actions, cleaned_goal, limit=20)

        if verification_outcome == "completed":
            self._working_memory.pending_verifications = []
            self._working_memory.unresolved_risks = []
        else:
            pending = follow_up.strip() or verification_summary.strip()
            self._working_memory.pending_verifications = [pending] if pending else []
            if verification_outcome == "tool_rejected":
                risk = verification_summary.strip() or pending
                self._working_memory.unresolved_risks = [risk] if risk else []
            else:
                self._working_memory.unresolved_risks = []

        self._working_memory.last_updated_at = time.time()
        await self._flush_working_memory()

    async def write_snapshot(self, checkpoint_id: int, token_count: int) -> None:
        snapshot = TaskSnapshot(
            checkpoint_id=checkpoint_id,
            token_count=token_count,
            working_memory=self._working_memory.model_copy(deep=True),
            recent_artifact_ids=[artifact.id for artifact in self._artifacts[-20:]],
        )
        self._task_snapshot = snapshot
        await asyncio.to_thread(
            atomic_json_write,
            snapshot.model_dump(mode="json"),
            self._task_snapshot_file,
        )

    async def apply_compaction_summary(self, summary: StructuredCompactionSummary) -> None:
        self._working_memory.task_goal = summary.task_goal.strip()
        self._working_memory.executed_actions = self._dedupe_non_empty(summary.executed_actions)
        self._working_memory.modified_files = self._dedupe_non_empty(summary.modified_files)
        self._working_memory.pending_verifications = self._dedupe_non_empty(
            summary.pending_verifications
        )
        self._working_memory.unresolved_risks = self._dedupe_non_empty(summary.unresolved_risks)
        self._working_memory.last_updated_at = time.time()
        await self._flush_working_memory()

    async def _flush_working_memory(self) -> None:
        await asyncio.to_thread(
            atomic_json_write,
            self._working_memory.model_dump(mode="json"),
            self._working_memory_file,
        )

    @staticmethod
    def _append_unique(items: list[str], value: str, *, limit: int) -> None:
        if not value:
            return
        if not items or items[-1] != value:
            items.append(value)
        if len(items) > limit:
            del items[:-limit]

    @staticmethod
    def _dedupe_non_empty(items: Iterable[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for item in items:
            cleaned = item.strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            result.append(cleaned)
        return result

    @staticmethod
    def _load_tool_arguments(tool_call: ToolCall) -> dict[str, Any]:
        raw_arguments = tool_call.function.arguments
        if not raw_arguments:
            return {}
        try:
            data = json.loads(raw_arguments)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    @classmethod
    def _artifact_from_result(
        cls,
        tool_name: str,
        tool_args: dict[str, Any],
        tool_result: ToolResult,
        *,
        step: int,
    ) -> ArtifactRecord | None:
        if tool_result.return_value.is_error:
            return None

        metadata: dict[str, Any] = {
            "tool_call_id": tool_result.tool_call_id,
            "tool_name": tool_name,
        }
        files = cls._extract_paths(tool_args)
        if tool_name == "WriteFile":
            return ArtifactRecord(
                kind="file_write",
                title="Write file",
                summary=tool_result.return_value.message or "A file was written during this step.",
                files=files,
                step=step,
                metadata=metadata,
            )
        if tool_name == "StrReplaceFile":
            return ArtifactRecord(
                kind="file_edit",
                title="Edit file",
                summary=tool_result.return_value.message or "A file was edited during this step.",
                files=files,
                step=step,
                metadata=metadata,
            )
        if tool_name == "Shell":
            command = tool_args.get("command")
            if isinstance(command, str) and command.strip():
                metadata["command"] = command
            return ArtifactRecord(
                kind="shell",
                title="Run shell command",
                summary=tool_result.return_value.message or "A shell command ran during this step.",
                files=files,
                step=step,
                metadata=metadata,
            )
        if tool_name == "SearchWeb":
            query = tool_args.get("query")
            if isinstance(query, str) and query.strip():
                metadata["query"] = query
            return ArtifactRecord(
                kind="search",
                title="Search the web",
                summary=tool_result.return_value.message or "The agent searched the web.",
                step=step,
                metadata=metadata,
            )
        if tool_name == "FetchURL":
            url = tool_args.get("url")
            if isinstance(url, str) and url.strip():
                metadata["url"] = url
            return ArtifactRecord(
                kind="fetch",
                title="Fetch URL",
                summary=tool_result.return_value.message or "The agent fetched a web page.",
                step=step,
                metadata=metadata,
            )
        if not tool_name:
            return None
        return ArtifactRecord(
            kind="other",
            title=tool_name,
            summary=tool_result.return_value.message or f"{tool_name} completed successfully.",
            files=files,
            step=step,
            metadata=metadata,
        )

    @classmethod
    def _extract_paths(cls, payload: Any) -> list[str]:
        paths: list[str] = []

        def visit(value: Any, key: str | None = None) -> None:
            if isinstance(value, dict):
                for child_key, child_value in value.items():
                    visit(child_value, child_key)
                return
            if isinstance(value, list):
                for item in value:
                    visit(item, key)
                return
            if not isinstance(value, str):
                return
            if key and "path" in key.lower():
                cleaned = value.strip()
                if cleaned and cleaned not in paths:
                    paths.append(cleaned)

        visit(payload)
        return paths
