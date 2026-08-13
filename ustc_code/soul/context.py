from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import aiofiles
import aiofiles.os
from kosong.message import Message

from ustc_code.soul.memory_store import (
    ArtifactRecord,
    ExactContextItem,
    MemoryStore,
    StructuredCompactionSummary,
    WorkingMemory,
)
from ustc_code.soul.message import system
from ustc_code.utils.logging import logger
from ustc_code.utils.path import next_available_rotation


class Context:
    def __init__(self, file_backend: Path):
        self._file_backend = file_backend
        self._memory_store = MemoryStore(file_backend.parent)
        self._history: list[Message] = []
        self._token_count: int = 0
        self._next_checkpoint_id: int = 0
        """The ID of the next checkpoint, starting from 0, incremented after each checkpoint."""
        self._system_prompt: str | None = None

    async def restore(self) -> bool:
        logger.debug("Restoring context from file: {file_backend}", file_backend=self._file_backend)
        if self._history:
            logger.error("The context storage is already modified")
            raise RuntimeError("The context storage is already modified")
        await self._memory_store.restore()
        if not self._file_backend.exists():
            logger.debug("No context file found, skipping restoration")
            return False
        if self._file_backend.stat().st_size == 0:
            logger.debug("Empty context file, skipping restoration")
            return False

        async with aiofiles.open(self._file_backend, encoding="utf-8", errors="replace") as f:
            async for line in f:
                if not line.strip():
                    continue
                try:
                    line_json = json.loads(line)
                except json.JSONDecodeError:
                    logger.warning(
                        "Skipping malformed context record in {file_backend}",
                        file_backend=self._file_backend,
                    )
                    continue
                if line_json["role"] == "_system_prompt":
                    self._system_prompt = line_json["content"]
                    continue
                if line_json["role"] == "_usage":
                    self._token_count = line_json["token_count"]
                    continue
                if line_json["role"] == "_checkpoint":
                    self._next_checkpoint_id = line_json["id"] + 1
                    continue
                message = Message.model_validate(line_json)
                self._history.append(message)

        return True

    @property
    def history(self) -> Sequence[Message]:
        return self._history

    @property
    def token_count(self) -> int:
        return self._token_count

    @property
    def n_checkpoints(self) -> int:
        return self._next_checkpoint_id

    @property
    def system_prompt(self) -> str | None:
        return self._system_prompt

    @property
    def file_backend(self) -> Path:
        return self._file_backend

    @property
    def working_memory(self) -> WorkingMemory:
        return self._memory_store.working_memory

    @property
    def artifacts(self) -> list[ArtifactRecord]:
        return self._memory_store.artifacts

    @property
    def exact_context(self) -> list[ExactContextItem]:
        return self._memory_store.exact_context

    async def write_system_prompt(self, prompt: str) -> None:
        """Write the system prompt as the first record of the context file.

        If the file is empty, writes it directly. If the file already has content
        (e.g. a legacy session without system prompt), prepends it atomically via a
        temporary file to avoid corruption on crash and avoid loading the entire file
        into memory.
        """
        prompt_line = json.dumps({"role": "_system_prompt", "content": prompt}) + "\n"

        if not self._file_backend.exists() or self._file_backend.stat().st_size == 0:
            async with aiofiles.open(self._file_backend, "w", encoding="utf-8") as f:
                await f.write(prompt_line)
        else:
            tmp_path = self._file_backend.with_suffix(".tmp")
            async with aiofiles.open(tmp_path, "w", encoding="utf-8") as tmp_f:
                await tmp_f.write(prompt_line)
                async with aiofiles.open(self._file_backend, encoding="utf-8") as src_f:
                    while True:
                        chunk = await src_f.read(64 * 1024)
                        if not chunk:
                            break
                        await tmp_f.write(chunk)
            await aiofiles.os.replace(tmp_path, self._file_backend)

        self._system_prompt = prompt

    async def checkpoint(self, add_user_message: bool) -> int:
        checkpoint_id = self._next_checkpoint_id
        self._next_checkpoint_id += 1
        logger.debug("Checkpointing, ID: {id}", id=checkpoint_id)

        async with aiofiles.open(self._file_backend, "a", encoding="utf-8") as f:
            await f.write(json.dumps({"role": "_checkpoint", "id": checkpoint_id}) + "\n")
        if add_user_message:
            await self.append_message(
                Message(role="user", content=[system(f"CHECKPOINT {checkpoint_id}")])
            )
        return checkpoint_id

    async def revert_to(self, checkpoint_id: int):
        """
        Revert the context to the specified checkpoint.
        After this, the specified checkpoint and all subsequent content will be
        removed from the context. File backend will be rotated.

        Args:
            checkpoint_id (int): The ID of the checkpoint to revert to. 0 is the first checkpoint.

        Raises:
            ValueError: When the checkpoint does not exist.
            RuntimeError: When no available rotation path is found.
        """

        logger.debug("Reverting checkpoint, ID: {id}", id=checkpoint_id)
        if checkpoint_id >= self._next_checkpoint_id:
            logger.error("Checkpoint {checkpoint_id} does not exist", checkpoint_id=checkpoint_id)
            raise ValueError(f"Checkpoint {checkpoint_id} does not exist")

        # rotate the context file
        rotated_file_path = await next_available_rotation(self._file_backend)
        if rotated_file_path is None:
            logger.error("No available rotation path found")
            raise RuntimeError("No available rotation path found")
        await aiofiles.os.replace(self._file_backend, rotated_file_path)
        logger.debug(
            "Rotated context file: {rotated_file_path}", rotated_file_path=rotated_file_path
        )

        # restore the context until the specified checkpoint
        self._history.clear()
        self._token_count = 0
        self._next_checkpoint_id = 0
        self._system_prompt = None
        async with (
            aiofiles.open(rotated_file_path, encoding="utf-8") as old_file,
            aiofiles.open(self._file_backend, "w", encoding="utf-8") as new_file,
        ):
            async for line in old_file:
                if not line.strip():
                    continue

                line_json = json.loads(line)
                if line_json["role"] == "_checkpoint" and line_json["id"] == checkpoint_id:
                    break

                await new_file.write(line)
                if line_json["role"] == "_system_prompt":
                    self._system_prompt = line_json["content"]
                elif line_json["role"] == "_usage":
                    self._token_count = line_json["token_count"]
                elif line_json["role"] == "_checkpoint":
                    self._next_checkpoint_id = line_json["id"] + 1
                else:
                    message = Message.model_validate(line_json)
                    self._history.append(message)

    async def clear(self, *, preserve_memory: bool = False):
        """
        Clear the context history.
        This is almost equivalent to revert_to(0), but without relying on the assumption
        that the first checkpoint exists.
        File backend will be rotated.

        Raises:
            RuntimeError: When no available rotation path is found.
        """

        logger.debug("Clearing context")

        # rotate the context file
        rotated_file_path = await next_available_rotation(self._file_backend)
        if rotated_file_path is None:
            logger.error("No available rotation path found")
            raise RuntimeError("No available rotation path found")
        await aiofiles.os.replace(self._file_backend, rotated_file_path)
        self._file_backend.touch()
        logger.debug(
            "Rotated context file: {rotated_file_path}", rotated_file_path=rotated_file_path
        )

        self._history.clear()
        self._token_count = 0
        self._next_checkpoint_id = 0
        self._system_prompt = None
        if not preserve_memory:
            await self._memory_store.clear()

    async def append_message(self, message: Message | Sequence[Message]):
        logger.debug("Appending message(s) to context: {message}", message=message)
        messages = [message] if isinstance(message, Message) else message
        self._history.extend(messages)

        async with aiofiles.open(self._file_backend, "a", encoding="utf-8") as f:
            for message in messages:
                await f.write(message.model_dump_json(exclude_none=True) + "\n")

    async def update_token_count(self, token_count: int):
        logger.debug("Updating token count in context: {token_count}", token_count=token_count)
        self._token_count = token_count

        async with aiofiles.open(self._file_backend, "a", encoding="utf-8") as f:
            await f.write(json.dumps({"role": "_usage", "token_count": token_count}) + "\n")

    async def remember_user_request(self, text: str) -> None:
        await self._memory_store.remember_user_request(text)

    async def remember_tool_artifacts(
        self,
        tool_calls,
        tool_results,
        *,
        step: int,
    ) -> list[ArtifactRecord]:
        return await self._memory_store.append_artifacts(tool_calls, tool_results, step=step)

    async def remember_exact_context(
        self, items: Sequence[ExactContextItem]
    ) -> list[ExactContextItem]:
        return await self._memory_store.append_exact_context(items)

    async def remember_step_outcome(
        self,
        *,
        goal: str,
        verification_summary: str,
        follow_up: str,
        verification_outcome: Literal["continue", "tool_rejected", "completed"],
    ) -> None:
        await self._memory_store.update_after_step(
            goal=goal,
            verification_summary=verification_summary,
            follow_up=follow_up,
            verification_outcome=verification_outcome,
        )

    async def write_task_snapshot(self, checkpoint_id: int) -> None:
        await self._memory_store.write_snapshot(checkpoint_id, self._token_count)

    async def apply_compaction_summary(self, summary: StructuredCompactionSummary) -> None:
        await self._memory_store.apply_compaction_summary(summary)
