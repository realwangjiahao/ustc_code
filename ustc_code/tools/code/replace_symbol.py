import ast
from collections.abc import Callable
from pathlib import Path
from typing import Literal, override

from kosong.tooling import CallableTool2, ToolError, ToolReturnValue
from pydantic import BaseModel, Field

from ustc_code.soul.agent import Runtime
from ustc_code.soul.approval import Approval
from ustc_code.soul.approval_actions import ApprovalActions
from ustc_code.tools.code.models import Symbol
from ustc_code.tools.code.service import CodeStructureService
from ustc_code.tools.display import DisplayBlock
from ustc_code.tools.file.plan_mode import inspect_plan_edit_target
from ustc_code.tools.utils import ToolRejectedError
from ustc_code.utils.diff import build_diff_blocks
from ustc_code.utils.path import is_within_workspace


class Params(BaseModel):
    path: str = Field(description="The Python file containing the uniquely selected entity.")
    selector: str = Field(description="A unique symbol selector.")
    expected_digest: str = Field(
        description="Digest returned by ReadSymbol for the original entity."
    )
    code: str | None = Field(
        description="Complete replacement source; omit only when removing.", default=None
    )


class EditSymbol(CallableTool2[Params]):
    operation: Literal["replace", "remove"]

    def __init__(self, runtime: Runtime, approval: Approval) -> None:
        super().__init__()
        self._service = CodeStructureService(runtime)
        self._work_dir = runtime.builtin_args.USTC_CODE_WORK_DIR
        self._additional_dirs = runtime.additional_dirs
        self._approval = approval
        self._plan_mode_checker: Callable[[], bool] | None = None
        self._plan_file_path_getter: Callable[[], Path | None] | None = None

    def bind_plan_mode(
        self, checker: Callable[[], bool], path_getter: Callable[[], Path | None]
    ) -> None:
        """Bind plan-mode callbacks shared with other file-editing tools."""
        self._plan_mode_checker = checker
        self._plan_file_path_getter = path_getter

    @override
    async def __call__(self, params: Params) -> ToolReturnValue:
        resolved = await self._service.resolve_path(params.path)
        if isinstance(resolved, ToolError):
            return resolved
        if not await resolved.is_file():
            return ToolError(message=f"`{params.path}` is not a file.", brief="Invalid path")
        plan_target = inspect_plan_edit_target(
            resolved,
            plan_mode_checker=self._plan_mode_checker,
            plan_file_path_getter=self._plan_file_path_getter,
        )
        if isinstance(plan_target, ToolError):
            return plan_target
        symbols = await self._service.symbols(resolved)
        if isinstance(symbols, ToolError):
            return ToolReturnValue(
                is_error=True,
                output="",
                message=(
                    f"Structured {self.operation} is unavailable: {symbols.message} "
                    "Use StrReplaceFile only after explicitly confirming the text target."
                ),
                display=[],
                extras={"strategy": "write_fallback_required", "reason": symbols.brief},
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
        if symbol.digest != params.expected_digest:
            return ToolError(
                message=(
                    f"`{symbol.selector}` changed since it was read. Call ReadSymbol again "
                    "before editing."
                ),
                brief="Stale symbol",
            )
        if self.operation == "replace" and params.code is None:
            return ToolError(
                message="Replacement code is required.",
                brief="Missing replacement code",
            )

        old_text = await resolved.read_text(errors="replace")
        new_text = self._apply_edit(old_text, symbol, params.code or "")
        try:
            ast.parse(new_text, filename=str(resolved))
        except SyntaxError as exc:
            return ToolError(
                message=f"Replacement would make `{resolved}` invalid Python: {exc.msg}.",
                brief="Invalid syntax",
            )

        diff_blocks: list[DisplayBlock] = list(build_diff_blocks(str(resolved), old_text, new_text))
        action = (
            ApprovalActions.EDIT_WORKSPACE_FILE
            if is_within_workspace(resolved, self._work_dir, self._additional_dirs)
            else ApprovalActions.EDIT_OUTSIDE_WORKSPACE_FILE
        )
        if not plan_target.is_plan_target and not await self._approval.request(
            self.name,
            action,
            f"{self.operation.capitalize()} symbol `{symbol.selector}` in `{resolved}`",
            display=diff_blocks,
        ):
            return ToolRejectedError()
        await resolved.write_text(new_text, errors="replace")
        return ToolReturnValue(
            is_error=False,
            output="",
            message=f"{self.operation.capitalize()}d `{symbol.selector}` after syntax validation.",
            display=diff_blocks,
            extras={
                "strategy": "structured",
                "guarantee": "syntax_validated",
                "selector": symbol.selector,
            },
        )

    @staticmethod
    def _apply_edit(text: str, symbol: Symbol, replacement: str) -> str:
        lines = text.splitlines(keepends=True)
        if replacement and not replacement.endswith("\n"):
            replacement += "\n"
        before = "".join(lines[: symbol.start_line - 1])
        after = "".join(lines[symbol.end_line :])
        return before + replacement + after


class ReplaceSymbol(EditSymbol):
    name = "ReplaceSymbol"
    description = "Replace one Python class or function and reject invalid syntax or stale content."
    params = Params
    operation = "replace"

    def __init__(self, runtime: Runtime, approval: Approval) -> None:
        super().__init__(runtime, approval)


class RemoveSymbol(EditSymbol):
    name = "RemoveSymbol"
    description = "Remove one Python class or function and reject invalid syntax or stale content."
    params = Params
    operation = "remove"

    def __init__(self, runtime: Runtime, approval: Approval) -> None:
        super().__init__(runtime, approval)
