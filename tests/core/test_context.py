"""Tests for Context class, focusing on system prompt persistence in context.jsonl."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from kosong.message import Message, Role

from ustc_code.soul.context import Context
from ustc_code.soul.memory_store import ExactContextItem
from ustc_code.wire.types import TextPart


def _write_lines(path: Path, lines: list[dict]) -> None:
    """Write JSON lines to a file."""
    path.write_text(
        "".join(json.dumps(line) + "\n" for line in lines),
        encoding="utf-8",
    )


def _read_lines(path: Path) -> list[dict]:
    """Read all JSON lines from a file."""
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _message_dict(role: Role, text: str) -> dict:
    """Create a serialized message dict."""
    return json.loads(
        Message(role=role, content=[TextPart(text=text)]).model_dump_json(exclude_none=True)
    )


# --- write_system_prompt tests ---


@pytest.mark.asyncio
async def test_write_system_prompt_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    path.touch()
    ctx = Context(file_backend=path)

    await ctx.write_system_prompt("You are a helpful assistant.")

    assert ctx.system_prompt == "You are a helpful assistant."
    lines = _read_lines(path)
    assert len(lines) == 1
    assert lines[0] == {"role": "_system_prompt", "content": "You are a helpful assistant."}


@pytest.mark.asyncio
async def test_write_system_prompt_nonexistent_file(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    ctx = Context(file_backend=path)

    await ctx.write_system_prompt("Test prompt")

    assert ctx.system_prompt == "Test prompt"
    assert path.exists()
    lines = _read_lines(path)
    assert lines[0]["role"] == "_system_prompt"


@pytest.mark.asyncio
async def test_write_system_prompt_prepends_to_existing(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    msg = _message_dict("user", "Hello")
    _write_lines(path, [msg])

    ctx = Context(file_backend=path)
    await ctx.write_system_prompt("Prepended prompt")

    lines = _read_lines(path)
    assert len(lines) == 2
    assert lines[0] == {"role": "_system_prompt", "content": "Prepended prompt"}
    assert lines[1] == msg


# --- restore tests ---


@pytest.mark.asyncio
async def test_restore_reads_system_prompt(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(
        path,
        [
            {"role": "_system_prompt", "content": "Frozen prompt"},
            _message_dict("user", "Hello"),
        ],
    )

    ctx = Context(file_backend=path)
    restored = await ctx.restore()

    assert restored is True
    assert ctx.system_prompt == "Frozen prompt"


@pytest.mark.asyncio
async def test_restore_without_system_prompt(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(path, [_message_dict("user", "Hello")])

    ctx = Context(file_backend=path)
    await ctx.restore()

    assert ctx.system_prompt is None


@pytest.mark.asyncio
async def test_restore_system_prompt_excluded_from_history(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(
        path,
        [
            {"role": "_system_prompt", "content": "System prompt here"},
            _message_dict("user", "Hello"),
            _message_dict("assistant", "Hi there"),
        ],
    )

    ctx = Context(file_backend=path)
    await ctx.restore()

    assert ctx.system_prompt == "System prompt here"
    assert len(ctx.history) == 2
    assert all(msg.role in ("user", "assistant") for msg in ctx.history)


@pytest.mark.asyncio
async def test_restore_with_all_record_types(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(
        path,
        [
            {"role": "_system_prompt", "content": "The system prompt"},
            _message_dict("user", "Hello"),
            {"role": "_usage", "token_count": 42},
            {"role": "_checkpoint", "id": 0},
            _message_dict("assistant", "World"),
            {"role": "_checkpoint", "id": 1},
        ],
    )

    ctx = Context(file_backend=path)
    await ctx.restore()

    assert ctx.system_prompt == "The system prompt"
    assert ctx.token_count == 42
    assert ctx.n_checkpoints == 2
    assert len(ctx.history) == 2


@pytest.mark.asyncio
async def test_restore_keeps_valid_history_when_the_last_record_is_truncated(
    tmp_path: Path,
) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(path, [_message_dict("user", "Keep this message")])
    with path.open("a", encoding="utf-8") as f:
        f.write('{"role":"assistant","content":')

    ctx = Context(file_backend=path)

    assert await ctx.restore() is True
    assert [message.extract_text(" ") for message in ctx.history] == ["Keep this message"]


@pytest.mark.asyncio
async def test_restore_keeps_valid_history_when_the_last_record_is_not_utf8(
    tmp_path: Path,
) -> None:
    path = tmp_path / "context.jsonl"
    valid_record = json.dumps(_message_dict("user", "Keep this message")).encode("utf-8")
    path.write_bytes(valid_record + b"\n\x80\xff\xfe\n")

    ctx = Context(file_backend=path)

    assert await ctx.restore() is True
    assert [message.extract_text(" ") for message in ctx.history] == ["Keep this message"]


# --- clear tests ---


@pytest.mark.asyncio
async def test_clear_resets_system_prompt(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(
        path,
        [
            {"role": "_system_prompt", "content": "Will be cleared"},
            _message_dict("user", "Hello"),
        ],
    )

    ctx = Context(file_backend=path)
    await ctx.restore()
    assert ctx.system_prompt == "Will be cleared"

    await ctx.clear()

    assert ctx.system_prompt is None
    assert len(ctx.history) == 0


# --- revert_to tests ---


@pytest.mark.asyncio
async def test_revert_preserves_system_prompt(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(
        path,
        [
            {"role": "_system_prompt", "content": "Preserved prompt"},
            _message_dict("user", "Before checkpoint"),
            {"role": "_checkpoint", "id": 0},
            _message_dict("user", "After checkpoint"),
            {"role": "_checkpoint", "id": 1},
        ],
    )

    ctx = Context(file_backend=path)
    await ctx.restore()
    assert ctx.system_prompt == "Preserved prompt"
    assert len(ctx.history) == 2

    # revert_to(1) removes checkpoint 1 and everything after it;
    # both messages (before checkpoint 0 and between 0 and 1) are preserved
    await ctx.revert_to(1)

    assert ctx.system_prompt == "Preserved prompt"
    assert len(ctx.history) == 2

    # revert_to(0) removes checkpoint 0 and everything after it;
    # only the first message is preserved
    await ctx.revert_to(0)

    assert ctx.system_prompt == "Preserved prompt"
    assert len(ctx.history) == 1


@pytest.mark.asyncio
async def test_revert_preserves_system_prompt_in_file(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(
        path,
        [
            {"role": "_system_prompt", "content": "File preserved"},
            _message_dict("user", "Message 1"),
            {"role": "_checkpoint", "id": 0},
            _message_dict("user", "Message 2"),
            {"role": "_checkpoint", "id": 1},
        ],
    )

    ctx = Context(file_backend=path)
    await ctx.restore()
    await ctx.revert_to(1)

    lines = _read_lines(path)
    assert lines[0] == {"role": "_system_prompt", "content": "File preserved"}


# --- round-trip tests ---


@pytest.mark.asyncio
async def test_write_system_prompt_then_restore(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    path.touch()

    ctx1 = Context(file_backend=path)
    await ctx1.write_system_prompt("Round trip prompt")

    ctx2 = Context(file_backend=path)
    await ctx2.restore()

    assert ctx2.system_prompt == "Round trip prompt"


@pytest.mark.asyncio
async def test_write_append_messages_then_restore(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    path.touch()

    ctx1 = Context(file_backend=path)
    await ctx1.write_system_prompt("Frozen system prompt")
    await ctx1.append_message(Message(role="user", content=[TextPart(text="Hello")]))
    await ctx1.append_message(Message(role="assistant", content=[TextPart(text="Hi")]))

    ctx2 = Context(file_backend=path)
    await ctx2.restore()

    assert ctx2.system_prompt == "Frozen system prompt"
    assert len(ctx2.history) == 2
    assert ctx2.history[0].role == "user"
    assert ctx2.history[1].role == "assistant"


@pytest.mark.asyncio
async def test_prepend_then_restore(tmp_path: Path) -> None:
    """Legacy session migration: prepend system prompt to existing messages, then restore."""
    path = tmp_path / "context.jsonl"
    _write_lines(
        path,
        [
            _message_dict("user", "Old message 1"),
            _message_dict("assistant", "Old reply 1"),
        ],
    )

    ctx1 = Context(file_backend=path)
    await ctx1.write_system_prompt("Migrated prompt")

    ctx2 = Context(file_backend=path)
    await ctx2.restore()

    assert ctx2.system_prompt == "Migrated prompt"
    assert len(ctx2.history) == 2


# --- file format verification ---


@pytest.mark.asyncio
async def test_system_prompt_is_first_line_in_file(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    path.touch()

    ctx = Context(file_backend=path)
    await ctx.write_system_prompt("First line prompt")
    await ctx.append_message(Message(role="user", content=[TextPart(text="Second line")]))
    await ctx.checkpoint(add_user_message=False)
    await ctx.update_token_count(100)

    lines = _read_lines(path)
    assert lines[0]["role"] == "_system_prompt"
    assert lines[0]["content"] == "First line prompt"
    assert lines[1]["role"] == "user"
    assert lines[2]["role"] == "_checkpoint"
    assert lines[3]["role"] == "_usage"


@pytest.mark.asyncio
async def test_exact_context_survives_compaction_and_is_restored(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    ctx = Context(file_backend=path)
    evidence = [
        ExactContextItem(kind="error", content="TypeError: process() missing 1 required argument"),
        ExactContextItem(kind="signature", content="def process(x: Foo) -> Bar:"),
    ]

    await ctx.remember_exact_context(evidence)

    restored = Context(file_backend=path)
    await restored.restore()

    assert [(item.kind, item.content) for item in restored.exact_context] == [
        ("error", "TypeError: process() missing 1 required argument"),
        ("signature", "def process(x: Foo) -> Bar:"),
    ]


@pytest.mark.asyncio
async def test_restore_ignores_corrupted_memory_files(tmp_path: Path) -> None:
    path = tmp_path / "context.jsonl"
    _write_lines(path, [_message_dict("user", "Keep this message")])
    (tmp_path / "working_memory.json").write_text("{truncated", encoding="utf-8")
    (tmp_path / "artifacts.jsonl").write_text("{bad record}\n", encoding="utf-8")
    (tmp_path / "exact_context.jsonl").write_text("{bad record}\n", encoding="utf-8")
    (tmp_path / "task_snapshot.json").write_text("{truncated", encoding="utf-8")

    ctx = Context(file_backend=path)

    assert await ctx.restore() is True
    assert [message.extract_text(" ") for message in ctx.history] == ["Keep this message"]
    assert ctx.working_memory.task_goal == ""
    assert ctx.artifacts == []
    assert ctx.exact_context == []
