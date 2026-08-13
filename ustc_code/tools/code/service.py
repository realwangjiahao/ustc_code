from __future__ import annotations

from pathlib import Path

from kaos.path import KaosPath
from kosong.tooling import ToolError

from ustc_code.soul.agent import Runtime
from ustc_code.tools.code.models import Symbol
from ustc_code.tools.code.python_ast import PythonSyntaxError, parse_symbols, supports_path
from ustc_code.utils.path import is_within_workspace


class CodeStructureService:
    """Resolve Python source entities while preserving text-tool fallbacks."""

    def __init__(self, runtime: Runtime) -> None:
        self._work_dir = runtime.builtin_args.USTC_CODE_WORK_DIR
        self._additional_dirs = runtime.additional_dirs

    async def resolve_path(self, raw_path: str) -> KaosPath | ToolError:
        if not raw_path:
            return ToolError(message="File path cannot be empty.", brief="Empty file path")
        path = KaosPath(raw_path).expanduser()
        resolved = path.canonical()
        if (
            not is_within_workspace(resolved, self._work_dir, self._additional_dirs)
            and not path.is_absolute()
        ):
            return ToolError(
                message=(
                    f"`{path}` is not an absolute path. You must provide an absolute path "
                    "outside the working directory."
                ),
                brief="Invalid path",
            )
        if not await resolved.exists():
            return ToolError(message=f"`{raw_path}` does not exist.", brief="File not found")
        return resolved

    def relative_path(self, path: Path) -> str:
        for root in (Path(str(self._work_dir)), *(Path(str(p)) for p in self._additional_dirs)):
            try:
                return str(path.relative_to(root))
            except ValueError:
                continue
        return str(path)

    async def symbols(self, path: KaosPath) -> list[Symbol] | ToolError:
        local_path = Path(str(path))
        if local_path.is_dir():
            result: list[Symbol] = []
            for candidate in local_path.rglob("*.py"):
                result_or_error = await self.symbols(KaosPath(str(candidate)))
                if isinstance(result_or_error, ToolError):
                    continue
                result.extend(result_or_error)
            return result
        if not supports_path(local_path):
            return ToolError(
                message=f"Unsupported language: `{local_path.suffix.lstrip('.') or 'unknown'}`.",
                brief="Unsupported language",
            )
        try:
            text = await path.read_text(errors="replace")
            return parse_symbols(local_path, text, self.relative_path(local_path))
        except PythonSyntaxError as exc:
            message = (
                "Cannot use structured code tools because "
                f"`{path}` has invalid Python syntax: {exc}"
            )
            return ToolError(
                message=message,
                brief="Source syntax error",
            )

    @staticmethod
    def match(symbols: list[Symbol], selector: str) -> list[Symbol]:
        normalized = selector.removeprefix("./")
        matches: list[Symbol] = []
        for symbol in symbols:
            full = symbol.selector
            qualified = full.split("::", maxsplit=1)[1]
            if normalized in (full, qualified) or qualified.endswith(f".{normalized}"):
                matches.append(symbol)
        return matches
