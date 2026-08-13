from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

NAME = "USTC Code"
CLI_COMMAND = "ustc-code"
PACKAGE_NAME = "ustc-code"
LEGACY_PACKAGE_NAME = "ustc-code"

if TYPE_CHECKING:
    VERSION: str
    USER_AGENT: str


@cache
def get_version() -> str:
    import tomllib
    from importlib import metadata

    try:
        return metadata.version(PACKAGE_NAME)
    except metadata.PackageNotFoundError:
        try:
            return metadata.version(LEGACY_PACKAGE_NAME)
        except metadata.PackageNotFoundError:
            pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
            if pyproject.exists():
                data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
                return data["project"]["version"]
            raise


@cache
def get_user_agent() -> str:
    return f"USTCCode/{get_version()}"


def __getattr__(name: str) -> str:
    if name == "VERSION":
        return get_version()
    if name == "USER_AGENT":
        return get_user_agent()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "CLI_COMMAND",
    "LEGACY_PACKAGE_NAME",
    "NAME",
    "PACKAGE_NAME",
    "USER_AGENT",
    "VERSION",
    "get_user_agent",
    "get_version",
]
