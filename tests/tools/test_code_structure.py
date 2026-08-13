"""Tests for Python entity-level code tools."""

from __future__ import annotations

from kaos.path import KaosPath

from tests.conftest import tool_call_context
from ustc_code.tools.code import FindSymbol, ReadSymbol, RemoveSymbol, ReplaceSymbol
from ustc_code.tools.code.find_symbol import Params as FindParams
from ustc_code.tools.code.read_symbol import Params as ReadParams
from ustc_code.tools.code.replace_symbol import Params as ReplaceParams


async def _write_sample_module(temp_work_dir: KaosPath) -> KaosPath:
    path = temp_work_dir / "sample.py"
    await path.write_text(
        '"""Sample module."""\n\n'
        "class Handler:\n"
        "    def handle(self, value: str) -> str:\n"
        "        return value.upper()\n\n\n"
        "def parse_config(raw: str) -> str:\n"
        "    return raw.strip()\n"
    )
    return path


async def test_find_symbol_returns_qualified_entity(runtime, temp_work_dir: KaosPath):
    path = await _write_sample_module(temp_work_dir)

    result = await FindSymbol(runtime)(FindParams(query="Handler.handle", path=str(path)))

    assert not result.is_error
    assert "sample.py::Handler.handle" in result.output
    assert result.extras == {"strategy": "structured", "guarantee": "ast_entity"}


async def test_find_symbol_in_conditional_block(runtime, temp_work_dir: KaosPath):
    path = temp_work_dir / "conditional.py"
    await path.write_text(
        "from typing import TYPE_CHECKING\n\n"
        "if TYPE_CHECKING:\n"
        "    class OnlyForTyping:\n"
        "        pass\n"
    )

    result = await FindSymbol(runtime)(FindParams(query="OnlyForTyping", path=str(path)))

    assert not result.is_error
    assert "conditional.py::OnlyForTyping" in result.output


async def test_read_symbol_returns_complete_syntax_unit(runtime, temp_work_dir: KaosPath):
    path = await _write_sample_module(temp_work_dir)

    result = await ReadSymbol(runtime)(ReadParams(path=str(path), selector="Handler.handle"))

    assert not result.is_error
    assert result.output == (
        "    def handle(self, value: str) -> str:\n        return value.upper()\n"
    )
    assert result.extras is not None
    assert result.extras["strategy"] == "structured"
    assert result.extras["selector"] == "sample.py::Handler.handle"
    assert isinstance(result.extras["digest"], str)


async def test_read_symbol_falls_back_for_non_python_text(runtime, temp_work_dir: KaosPath):
    path = temp_work_dir / "settings.toml"
    await path.write_text("enabled = true\n")

    result = await ReadSymbol(runtime)(ReadParams(path=str(path), selector="enabled"))

    assert not result.is_error
    assert result.output == "enabled = true\n"
    assert result.extras == {
        "strategy": "text_fallback",
        "guarantee": "text_only",
        "reason": "unsupported_language: toml",
    }


async def test_replace_symbol_validates_digest_and_syntax(
    runtime, approval, temp_work_dir: KaosPath
):
    path = await _write_sample_module(temp_work_dir)
    read_result = await ReadSymbol(runtime)(ReadParams(path=str(path), selector="parse_config"))
    assert read_result.extras is not None
    digest = read_result.extras["digest"]
    assert isinstance(digest, str)

    with tool_call_context("ReplaceSymbol"):
        result = await ReplaceSymbol(runtime, approval)(
            ReplaceParams(
                path=str(path),
                selector="parse_config",
                code="def parse_config(raw: str) -> str:\n    return raw.lower()\n",
                expected_digest=digest,
            )
        )

    assert not result.is_error
    assert result.extras == {
        "strategy": "structured",
        "guarantee": "syntax_validated",
        "selector": "sample.py::parse_config",
    }
    assert "return raw.lower()" in await path.read_text()


async def test_replace_symbol_rejects_stale_digest_without_writing(
    runtime, approval, temp_work_dir: KaosPath
):
    path = await _write_sample_module(temp_work_dir)
    original = await path.read_text()

    result = await ReplaceSymbol(runtime, approval)(
        ReplaceParams(
            path=str(path),
            selector="parse_config",
            code="def parse_config(raw: str) -> str:\n    return raw.lower()\n",
            expected_digest="sha256:stale",
        )
    )

    assert result.is_error
    assert result.brief == "Stale symbol"
    assert await path.read_text() == original


async def test_replace_symbol_rejects_invalid_syntax_without_writing(
    runtime, approval, temp_work_dir: KaosPath
):
    path = await _write_sample_module(temp_work_dir)
    original = await path.read_text()
    read_result = await ReadSymbol(runtime)(ReadParams(path=str(path), selector="parse_config"))
    assert read_result.extras is not None
    digest = read_result.extras["digest"]
    assert isinstance(digest, str)

    result = await ReplaceSymbol(runtime, approval)(
        ReplaceParams(
            path=str(path),
            selector="parse_config",
            code="def parse_config(:\n    pass\n",
            expected_digest=digest,
        )
    )

    assert result.is_error
    assert result.brief == "Invalid syntax"
    assert await path.read_text() == original


async def test_remove_symbol_requires_unique_selector(runtime, approval, temp_work_dir: KaosPath):
    path = temp_work_dir / "sample.py"
    content = (
        "class One:\n"
        "    def duplicate(self):\n"
        "        return 1\n\n"
        "class Two:\n"
        "    def duplicate(self):\n"
        "        return 2\n"
    )
    await path.write_text(content)

    result = await RemoveSymbol(runtime, approval)(
        ReplaceParams(path=str(path), selector="duplicate", expected_digest="sha256:unused")
    )

    assert result.is_error
    assert result.brief == "Ambiguous symbol"
    assert await path.read_text() == content
