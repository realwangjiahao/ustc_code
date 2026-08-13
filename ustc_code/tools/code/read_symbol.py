from pathlib import Path
from typing import override

from kosong.tooling import CallableTool2, ToolError, ToolReturnValue
from pydantic import BaseModel, Field

from ustc_code.soul.agent import Runtime
from ustc_code.tools.code.service import CodeStructureService


class Params(BaseModel):
    path: str = Field(description="The source file containing the symbol.")
    selector: str = Field(description="A unique selector, such as `ClassName.method`.")


class ReadSymbol(CallableTool2[Params]):
    name = "ReadSymbol"
    description = "Read a complete Python class or function selected by its AST entity name."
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
            if symbols.brief != "Unsupported language" or not await resolved.is_file():
                return symbols
            text = await resolved.read_text(errors="replace")
            return ToolReturnValue(
                is_error=False,
                output=text,
                message="Structured reading is unavailable; returned the file as text.",
                display=[],
                extras={
                    "strategy": "text_fallback",
                    "guarantee": "text_only",
                    "reason": f"unsupported_language: {suffix}",
                },
            )
        matches = self._service.match(symbols, params.selector)
        if not matches:
            return ToolError(
                message=f"Symbol `{params.selector}` was not found.",
                brief="Symbol not found",
            )
        if len(matches) > 1:
            options = ", ".join(symbol.selector for symbol in matches)
            return ToolError(
                message=f"Symbol `{params.selector}` is ambiguous. Use one of: {options}",
                brief="Ambiguous symbol",
            )
        symbol = matches[0]
        return ToolReturnValue(
            is_error=False,
            output=symbol.source,
            message=f"Read `{symbol.selector}`.",
            display=[],
            extras={
                "strategy": "structured",
                "guarantee": "ast_entity",
                "selector": symbol.selector,
                "digest": symbol.digest,
            },
        )
