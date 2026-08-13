from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Symbol:
    """A named Python syntax entity with a stable source range."""

    path: str
    selector: str
    kind: str
    start_line: int
    end_line: int
    source: str
    digest: str
