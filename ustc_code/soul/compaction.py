from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, NamedTuple, Protocol, runtime_checkable

import kosong
from kosong.chat_provider import TokenUsage
from kosong.message import Message
from kosong.tooling.empty import EmptyToolset

import ustc_code.prompts as prompts
from ustc_code.llm import LLM
from ustc_code.soul.memory_store import (
    ExactContextItem,
    ExactContextKind,
    StructuredCompactionSummary,
)
from ustc_code.soul.message import system
from ustc_code.utils.logging import logger
from ustc_code.wire.types import ContentPart, TextPart, ThinkPart


class CompactionResult(NamedTuple):
    messages: Sequence[Message]
    usage: TokenUsage | None
    memory_summary: StructuredCompactionSummary | None = None
    exact_context: Sequence[ExactContextItem] = ()

    @property
    def estimated_token_count(self) -> int:
        """Estimate the token count of the compacted messages.

        When LLM usage is available, ``usage.output`` gives the exact token count
        of the generated summary (the first message).  Preserved messages (all
        subsequent messages) are estimated from their text length.

        When usage is not available (no compaction LLM call was made), all
        messages are estimated from text length.

        The estimate is intentionally conservative — it will be replaced by the
        real value on the next LLM call.
        """
        if self.usage is not None and len(self.messages) > 0:
            summary_tokens = self.usage.output
            preserved_tokens = estimate_text_tokens(self.messages[1:])
            return summary_tokens + preserved_tokens

        return estimate_text_tokens(self.messages)


def estimate_text_tokens(messages: Sequence[Message]) -> int:
    """Estimate tokens from message text content using a character-based heuristic."""
    total_chars = 0
    for msg in messages:
        for part in msg.content:
            if isinstance(part, TextPart):
                total_chars += len(part.text)
    # ~4 chars per token for English; somewhat underestimates for CJK text,
    # but this is a temporary estimate that gets corrected on the next LLM call.
    return total_chars // 4


def should_auto_compact(
    token_count: int,
    max_context_size: int,
    *,
    trigger_ratio: float,
    reserved_context_size: int,
) -> bool:
    """Determine whether auto-compaction should be triggered.

    Returns True when either condition is met (whichever fires first):
    - Ratio-based: token_count >= max_context_size * trigger_ratio
    - Reserved-based: token_count + reserved_context_size >= max_context_size
    """
    return (
        token_count >= max_context_size * trigger_ratio
        or token_count + reserved_context_size >= max_context_size
    )


@runtime_checkable
class Compaction(Protocol):
    async def compact(
        self, messages: Sequence[Message], llm: LLM, *, custom_instruction: str = ""
    ) -> CompactionResult:
        """
        Compact a sequence of messages into a new sequence of messages.

        Args:
            messages (Sequence[Message]): The messages to compact.
            llm (LLM): The LLM to use for compaction.
            custom_instruction: Optional user instruction to guide compaction focus.

        Returns:
            CompactionResult: The compacted messages and token usage from the compaction LLM call.

        Raises:
            ChatProviderError: When the chat provider returns an error.
        """
        ...


if TYPE_CHECKING:

    def type_check(simple: SimpleCompaction):
        _: Compaction = simple


class CompactionSlots(NamedTuple):
    task_goal: str
    modified_files: set[str]
    pending_verifications: list[str]


FILE_PATH_RE = re.compile(
    r"(?:~?/)?[\w.\-]+(?:/[\w.\-]+)*\.(?:py|ts|tsx|js|jsx|md|json|toml|ya?ml|c|cpp|h|go|rs|java|sh|txt)"
)
EXACT_ERROR_RE = re.compile(
    r"(?:\b(?:TypeError|ValueError|KeyError|AttributeError|AssertionError|RuntimeError|"
    r"ImportError|ModuleNotFoundError|SyntaxError|NameError)\b|\b(?:ERROR|FAIL(?:ED)?)\b)",
    re.IGNORECASE,
)
SIGNATURE_RE = re.compile(r"^\s*(?:async\s+)?def\s+\w+\s*\(.*\)\s*(?:->\s*[^:]+)?\s*:$")
ASSERTION_RE = re.compile(r"^\s*assert\s+.+")
TEST_RESULT_RE = re.compile(
    r"\b\d+\s+(?:passed|failed|error|errors|skipped|xfailed|xpassed)\b", re.IGNORECASE
)


class SimpleCompaction:
    def __init__(self, max_preserved_messages: int = 2) -> None:
        self.max_preserved_messages = max_preserved_messages

    async def compact(
        self, messages: Sequence[Message], llm: LLM, *, custom_instruction: str = ""
    ) -> CompactionResult:
        compact_message, to_preserve = self.prepare(messages, custom_instruction=custom_instruction)
        if compact_message is None:
            return CompactionResult(messages=to_preserve, usage=None)

        # Call kosong.step to get the compacted context
        # TODO: set max completion tokens
        logger.debug("Compacting context...")
        result = await kosong.step(
            chat_provider=llm.chat_provider,
            system_prompt="You are a helpful assistant that compacts conversation context.",
            toolset=EmptyToolset(),
            history=[compact_message],
        )
        if result.usage:
            logger.debug(
                "Compaction used {input} input tokens and {output} output tokens",
                input=result.usage.input,
                output=result.usage.output,
            )

        content: list[ContentPart] = [
            system("Previous context has been compacted. Here is the compaction output:")
        ]
        compacted_msg = result.message

        # drop thinking parts if any
        content.extend(part for part in compacted_msg.content if not isinstance(part, ThinkPart))
        compacted_messages: list[Message] = [Message(role="user", content=content)]
        compacted_messages.extend(to_preserve)
        return CompactionResult(messages=compacted_messages, usage=result.usage)

    class PrepareResult(NamedTuple):
        compact_message: Message | None
        to_preserve: Sequence[Message]

    def prepare(
        self, messages: Sequence[Message], *, custom_instruction: str = ""
    ) -> PrepareResult:
        if not messages or self.max_preserved_messages <= 0:
            return self.PrepareResult(compact_message=None, to_preserve=messages)

        history = list(messages)
        preserve_start_index = len(history)
        n_preserved = 0
        for index in range(len(history) - 1, -1, -1):
            if history[index].role in {"user", "assistant"}:
                n_preserved += 1
                if n_preserved == self.max_preserved_messages:
                    preserve_start_index = index
                    break

        if n_preserved < self.max_preserved_messages:
            return self.PrepareResult(compact_message=None, to_preserve=messages)

        to_compact = history[:preserve_start_index]
        to_preserve = history[preserve_start_index:]

        if not to_compact:
            # Let's hope this won't exceed the context size limit
            return self.PrepareResult(compact_message=None, to_preserve=to_preserve)

        # Create input message for compaction
        compact_message = Message(role="user", content=[])
        for i, msg in enumerate(to_compact):
            compact_message.content.append(
                TextPart(text=f"## Message {i + 1}\nRole: {msg.role}\nContent:\n")
            )
            compact_message.content.extend(
                part for part in msg.content if isinstance(part, TextPart)
            )
        prompt_text = "\n" + prompts.COMPACT
        if custom_instruction:
            prompt_text += (
                "\n\n**User's Custom Compaction Instruction:**\n"
                "The user has specifically requested the following focus during compaction. "
                "You MUST prioritize this instruction above the default compression priorities:\n"
                f"{custom_instruction}"
            )
        compact_message.content.append(TextPart(text=prompt_text))
        return self.PrepareResult(compact_message=compact_message, to_preserve=to_preserve)


class StructuredCompaction(SimpleCompaction):
    def __init__(
        self,
        max_preserved_messages: int = 2,
        *,
        fallback_preserved_messages: int = 4,
    ) -> None:
        super().__init__(max_preserved_messages=max_preserved_messages)
        self._fallback = SimpleCompaction(max_preserved_messages=fallback_preserved_messages)

    async def compact(
        self, messages: Sequence[Message], llm: LLM, *, custom_instruction: str = ""
    ) -> CompactionResult:
        compact_message, to_preserve = self.prepare(messages, custom_instruction=custom_instruction)
        if compact_message is None:
            return CompactionResult(messages=to_preserve, usage=None, memory_summary=None)
        compacted_history = list(messages)[: len(messages) - len(to_preserve)]
        exact_context = self.extract_exact_context(compacted_history)

        logger.debug("Compacting context with structured memory summary...")
        result = await kosong.step(
            chat_provider=llm.chat_provider,
            system_prompt=(
                "You are a precise assistant that compacts agent context into task memory."
            ),
            toolset=EmptyToolset(),
            history=[compact_message],
        )
        if result.usage:
            logger.debug(
                "Structured compaction used {input} input tokens and {output} output tokens",
                input=result.usage.input,
                output=result.usage.output,
            )

        summary = self._parse_structured_summary(result.message.extract_text("\n"))
        quality_slots = self._extract_quality_slots(messages)
        if summary is None:
            logger.warning("Structured compaction returned invalid JSON, falling back")
            fallback = await self._fallback.compact(
                messages, llm, custom_instruction=custom_instruction
            )
            return self._with_exact_context(fallback, exact_context)
        if not self._passes_quality_gate(quality_slots, summary):
            logger.warning("Structured compaction failed quality gate, falling back")
            fallback = await self._fallback.compact(
                messages, llm, custom_instruction=custom_instruction
            )
            return self._with_exact_context(fallback, exact_context)

        content: list[ContentPart] = [
            system("Previous context has been compacted. Here is the structured task memory:"),
            TextPart(text=self._render_summary(summary)),
        ]
        compacted_messages: list[Message] = [Message(role="user", content=content)]
        if exact_context:
            compacted_messages.append(self._exact_context_message(exact_context))
        compacted_messages.extend(to_preserve)
        return CompactionResult(
            messages=compacted_messages,
            usage=result.usage,
            memory_summary=summary,
            exact_context=exact_context,
        )

    def prepare(
        self, messages: Sequence[Message], *, custom_instruction: str = ""
    ) -> SimpleCompaction.PrepareResult:
        prepared = super().prepare(messages, custom_instruction="")
        if prepared.compact_message is None:
            return prepared

        compact_message = prepared.compact_message.model_copy(deep=True)
        prompt_text = "\n" + prompts.COMPACT_STRUCTURED
        if custom_instruction:
            prompt_text += f"\n\nAdditional compaction focus from the user:\n{custom_instruction}"
        compact_message.content[-1] = TextPart(text=prompt_text)
        return self.PrepareResult(compact_message=compact_message, to_preserve=prepared.to_preserve)

    @staticmethod
    def extract_exact_context(messages: Sequence[Message]) -> list[ExactContextItem]:
        """Extract character-sensitive coding evidence before semantic compression."""
        evidence: list[ExactContextItem] = []
        seen: set[tuple[str, str]] = set()

        def add(kind: ExactContextKind, content: str) -> None:
            cleaned = content.strip()
            key = (kind, cleaned)
            if cleaned and key not in seen:
                evidence.append(ExactContextItem(kind=kind, content=cleaned))
                seen.add(key)

        for message in messages:
            lines = message.extract_text("\n").splitlines()
            index = 0
            while index < len(lines):
                line = lines[index]
                if line.startswith("diff --git "):
                    diff_lines = [line]
                    index += 1
                    while index < len(lines) and not lines[index].startswith("diff --git "):
                        if lines[index].startswith(("--- ", "+++ ", "@@ ", "+", "-", " ")):
                            diff_lines.append(lines[index])
                        else:
                            break
                        index += 1
                    add("diff", "\n".join(diff_lines))
                    continue
                if TEST_RESULT_RE.search(line):
                    add("test", line)
                elif EXACT_ERROR_RE.search(line):
                    add("error", line)
                elif ASSERTION_RE.match(line):
                    add("assertion", line)
                elif SIGNATURE_RE.match(line):
                    add("signature", line)
                index += 1
        return evidence

    @staticmethod
    def _with_exact_context(
        result: CompactionResult, exact_context: Sequence[ExactContextItem]
    ) -> CompactionResult:
        if not exact_context:
            return result
        messages = list(result.messages)
        messages.insert(1, StructuredCompaction._exact_context_message(exact_context))
        return CompactionResult(
            messages=messages,
            usage=result.usage,
            memory_summary=result.memory_summary,
            exact_context=exact_context,
        )

    @staticmethod
    def _exact_context_message(items: Sequence[ExactContextItem]) -> Message:
        sections = ["<exact-context>"]
        for item in items:
            sections.extend((f"[{item.kind}]", item.content))
        sections.append("</exact-context>")
        return Message(
            role="user",
            content=[
                system("Verbatim coding evidence retained across compaction. Do not alter it."),
                TextPart(text="\n".join(sections)),
            ],
        )

    @staticmethod
    def _parse_structured_summary(text: str) -> StructuredCompactionSummary | None:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end < start:
            return None
        payload = cleaned[start : end + 1]
        try:
            return StructuredCompactionSummary.model_validate_json(payload)
        except Exception:
            try:
                return StructuredCompactionSummary.model_validate(json.loads(payload))
            except Exception:
                return None

    @staticmethod
    def _extract_quality_slots(messages: Sequence[Message]) -> CompactionSlots:
        latest_goal = ""
        modified_files: set[str] = set()
        pending: list[str] = []

        for message in messages:
            text = message.extract_text(" ").strip()
            if message.role == "user" and text:
                latest_goal = text
            for match in FILE_PATH_RE.findall(text):
                modified_files.add(match)
            if any(keyword in text.lower() for keyword in ("todo", "verify", "next", "follow-up")):
                pending.append(text)

        return CompactionSlots(
            task_goal=latest_goal,
            modified_files=modified_files,
            pending_verifications=pending[-3:],
        )

    @staticmethod
    def _passes_quality_gate(
        before: CompactionSlots,
        after: StructuredCompactionSummary,
    ) -> bool:
        if before.task_goal and not after.task_goal.strip():
            return False

        combined_after_text = "\n".join(
            [
                after.summary,
                *after.executed_actions,
                *after.modified_files,
                *after.pending_verifications,
                *after.unresolved_risks,
            ]
        )
        if before.modified_files and not all(
            file_path in combined_after_text for file_path in before.modified_files
        ):
            return False
        return not before.pending_verifications or bool(after.pending_verifications)

    @staticmethod
    def _render_summary(summary: StructuredCompactionSummary) -> str:
        executed_actions = [f"- {item}" for item in summary.executed_actions] or ["- none"]
        modified_files = [f"- {item}" for item in summary.modified_files] or ["- none"]
        pending_verifications = [f"- {item}" for item in summary.pending_verifications] or [
            "- none"
        ]
        unresolved_risks = [f"- {item}" for item in summary.unresolved_risks] or ["- none"]
        sections = [
            "<task-memory>",
            f"Task goal: {summary.task_goal}",
            f"Summary: {summary.summary}",
            "",
            "Executed actions:",
            *executed_actions,
            "",
            "Modified files:",
            *modified_files,
            "",
            "Pending verifications:",
            *pending_verifications,
            "",
            "Unresolved risks:",
            *unresolved_risks,
            "</task-memory>",
        ]
        return "\n".join(sections)
