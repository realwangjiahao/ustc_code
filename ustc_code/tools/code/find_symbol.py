from pathlib import Path
from typing import override

from kosong.tooling import CallableTool2, ToolError, ToolReturnValue
from pydantic import BaseModel, Field

from ustc_code.soul.agent import Runtime
from ustc_code.tools.code.service import CodeStructureService


class Params(BaseModel):
    query: str = Field(description="A symbol name or qualified selector to find.")
    path: str = Field(description="A source file or directory to search.", default=".")


class FindSymbol(CallableTool2[Params]):
    name = "FindSymbol"
    description = "Find named Python classes and functions, returning qualified AST selectors."
    params = Params

    def __init__(self, runtime: Runtime) -> None:
        super().__init__()
        self._service = CodeStructureService(runtime)

    @override
    async def __call__(self, params: Params) -> ToolReturnValue:
        resolved = await self._service.resolve_path(params.path)
        if isinstance(resolved, ToolError):
            return resolved
        symbols = await self._service.symbols(resolved)
        if isinstance(symbols, ToolError):
            suffix = Path(str(resolved)).suffix.lstrip(".") or "unknown"
            if symbols.brief == "Unsupported language":
                return ToolReturnValue(
                    is_error=False,
                    output="",
                    message="Structured lookup is unavailable; use Grep for text search.",
                    display=[],
                    extras={
                        "strategy": "text_fallback",
                        "guarantee": "text_only",
                        "reason": f"unsupported_language: {suffix}",
                    },
                )
            return symbols
        matches = self._service.match(symbols, params.query)
        output = "".join(
            f"{symbol.selector} ({symbol.kind}, lines {symbol.start_line}-{symbol.end_line})\n"
            for symbol in matches
        )
        return ToolReturnValue(
            is_error=False,
            output=output,
            message=f"Found {len(matches)} symbol candidate(s).",
            display=[],
            extras={"strategy": "structured", "guarantee": "ast_entity"},
        )
