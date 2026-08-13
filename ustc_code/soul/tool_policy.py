from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlparse

from kaos.path import KaosPath
from kosong.tooling import BriefDisplayBlock, DisplayBlock

from ustc_code.soul.approval_actions import ApprovalActions
from ustc_code.tools.display import ShellDisplayBlock
from ustc_code.utils.path import is_within_workspace
from ustc_code.wire.types import ToolCall

if TYPE_CHECKING:
    from ustc_code.soul.agent import Runtime

type RiskLevel = Literal["low", "medium", "high", "critical"]
type ApprovalMode = Literal["none", "tool", "toolset"]
type CostHint = Literal["low", "medium", "high"]


@dataclass(frozen=True, slots=True)
class ToolPolicyMeta:
    risk_level: RiskLevel
    side_effect: bool
    retryable: bool
    idempotent: bool
    requires_approval: bool
    cost_hint: CostHint
    approval_mode: ApprovalMode = "none"
    semantic_action: str = ""


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    tool_name: str
    allowed: bool
    action: str
    risk_level: RiskLevel
    requires_approval: bool
    retryable: bool
    idempotent: bool
    approval_mode: ApprovalMode
    description: str
    reason: str = ""
    display: list[DisplayBlock] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)


DEFAULT_TOOL_POLICY: dict[str, ToolPolicyMeta] = {
    "ReadFile": ToolPolicyMeta(
        risk_level="low",
        side_effect=False,
        retryable=False,
        idempotent=True,
        requires_approval=False,
        cost_hint="low",
        semantic_action=ApprovalActions.READ_WORKSPACE_FILE,
    ),
    "ReadMediaFile": ToolPolicyMeta(
        risk_level="low",
        side_effect=False,
        retryable=False,
        idempotent=True,
        requires_approval=False,
        cost_hint="low",
        semantic_action=ApprovalActions.READ_WORKSPACE_FILE,
    ),
    "Glob": ToolPolicyMeta(
        risk_level="low",
        side_effect=False,
        retryable=False,
        idempotent=True,
        requires_approval=False,
        cost_hint="low",
        semantic_action=ApprovalActions.READ_WORKSPACE_FILE,
    ),
    "Grep": ToolPolicyMeta(
        risk_level="low",
        side_effect=False,
        retryable=False,
        idempotent=True,
        requires_approval=False,
        cost_hint="low",
        semantic_action=ApprovalActions.READ_WORKSPACE_FILE,
    ),
    "WriteFile": ToolPolicyMeta(
        risk_level="high",
        side_effect=True,
        retryable=False,
        idempotent=False,
        requires_approval=True,
        cost_hint="medium",
        approval_mode="tool",
        semantic_action=ApprovalActions.WRITE_WORKSPACE_FILE,
    ),
    "StrReplaceFile": ToolPolicyMeta(
        risk_level="high",
        side_effect=True,
        retryable=False,
        idempotent=False,
        requires_approval=True,
        cost_hint="medium",
        approval_mode="tool",
        semantic_action=ApprovalActions.EDIT_WORKSPACE_FILE,
    ),
    "Shell": ToolPolicyMeta(
        risk_level="high",
        side_effect=True,
        retryable=False,
        idempotent=False,
        requires_approval=True,
        cost_hint="high",
        approval_mode="tool",
        semantic_action=ApprovalActions.RUN_MUTATING_SHELL,
    ),
    "SearchWeb": ToolPolicyMeta(
        risk_level="medium",
        side_effect=False,
        retryable=True,
        idempotent=True,
        requires_approval=False,
        cost_hint="medium",
        semantic_action=ApprovalActions.SEARCH_WEB,
    ),
    "FetchURL": ToolPolicyMeta(
        risk_level="medium",
        side_effect=False,
        retryable=True,
        idempotent=True,
        requires_approval=True,
        cost_hint="medium",
        approval_mode="toolset",
        semantic_action=ApprovalActions.NETWORK_FETCH_EXTERNAL,
    ),
}


READ_ONLY_COMMAND_RE = re.compile(
    r"^\s*(?:pwd|ls|dir|cat|head|tail|wc|grep|rg|find|git status|git diff|git log|python --version|python3 --version)\b",
    re.IGNORECASE,
)

DANGEROUS_PATTERNS: list[tuple[re.Pattern[str], str, RiskLevel]] = [
    (re.compile(r"\brm\s+-rf\b", re.IGNORECASE), "recursive deletion", "critical"),
    (re.compile(r"\bgit\s+reset\s+--hard\b", re.IGNORECASE), "destructive git reset", "critical"),
    (re.compile(r"\bgit\s+checkout\s+--\b", re.IGNORECASE), "discarding local changes", "high"),
    (
        re.compile(r"(curl|wget).*\|\s*(sh|bash)", re.IGNORECASE),
        "piping remote content into a shell",
        "critical",
    ),
    (re.compile(r"\bchmod\s+-R\b", re.IGNORECASE), "recursive chmod", "high"),
    (re.compile(r"\bchown\s+-R\b", re.IGNORECASE), "recursive chown", "high"),
    (re.compile(r"(^|[\s;&|])>(?!>)"), "overwrite via shell redirection", "high"),
]

MUTATING_HINTS = (
    "mv ",
    "cp ",
    "sed -i",
    "perl -pi",
    "touch ",
    "mkdir ",
    "rmdir ",
    "git apply",
    "git clean",
)


class ToolPolicyEngine:
    def __init__(self, runtime: Runtime) -> None:
        self._runtime = runtime
        self._registry = DEFAULT_TOOL_POLICY.copy()

    def decide(self, tool_call: ToolCall, arguments: dict[str, Any]) -> PolicyDecision:
        tool_name = tool_call.function.name
        meta = self._registry.get(
            tool_name,
            ToolPolicyMeta(
                risk_level="medium",
                side_effect=False,
                retryable=False,
                idempotent=False,
                requires_approval=False,
                cost_hint="medium",
                semantic_action=tool_name.lower(),
            ),
        )

        match tool_name:
            case "Shell":
                return self._decide_shell(arguments, meta)
            case "WriteFile":
                return self._decide_file_write(arguments, meta, edit=False)
            case "StrReplaceFile":
                return self._decide_file_write(arguments, meta, edit=True)
            case "FetchURL":
                return self._decide_fetch(arguments, meta)
            case "SearchWeb":
                query = str(arguments.get("query", "")).strip()
                return PolicyDecision(
                    tool_name=tool_name,
                    allowed=True,
                    action=meta.semantic_action,
                    risk_level=meta.risk_level,
                    requires_approval=meta.requires_approval,
                    retryable=meta.retryable,
                    idempotent=meta.idempotent,
                    approval_mode=meta.approval_mode,
                    description=f"Search the web for `{query}`" if query else "Search the web",
                    reason="external search request",
                )
            case _:
                return PolicyDecision(
                    tool_name=tool_name,
                    allowed=True,
                    action=meta.semantic_action or tool_name.lower(),
                    risk_level=meta.risk_level,
                    requires_approval=meta.requires_approval,
                    retryable=meta.retryable,
                    idempotent=meta.idempotent,
                    approval_mode=meta.approval_mode,
                    description=f"Run tool `{tool_name}`",
                    reason="default policy decision",
                )

    def _decide_shell(self, arguments: dict[str, Any], meta: ToolPolicyMeta) -> PolicyDecision:
        command = str(arguments.get("command", "")).strip()
        run_in_background = bool(arguments.get("run_in_background", False))

        reasons: list[str] = []
        risk_level: RiskLevel = "low"
        action = ApprovalActions.RUN_READONLY_SHELL
        requires_approval = False

        if run_in_background:
            action = ApprovalActions.RUN_BACKGROUND_SHELL
            risk_level = "high"
            requires_approval = True
            reasons.append("background execution persists beyond the current step")

        for pattern, label, pattern_risk in DANGEROUS_PATTERNS:
            if pattern.search(command):
                reasons.append(label)
                risk_level = self._max_risk(risk_level, pattern_risk)
                action = ApprovalActions.RUN_MUTATING_SHELL if not run_in_background else action
                requires_approval = True

        lower = command.lower()
        if not READ_ONLY_COMMAND_RE.match(command) or any(hint in lower for hint in MUTATING_HINTS):
            action = ApprovalActions.RUN_MUTATING_SHELL if not run_in_background else action
            risk_level = self._max_risk(risk_level, "medium")
            requires_approval = True
            if not reasons:
                reasons.append("command may mutate files or repository state")

        affected_paths = self._extract_paths_from_command(command)
        brief_reason = "; ".join(reasons) if reasons else "read-only command"
        display: list[DisplayBlock] = [
            BriefDisplayBlock(text=f"Risk: {risk_level.upper()}"),
            BriefDisplayBlock(text=f"Why: {brief_reason}"),
            ShellDisplayBlock(language="bash", command=command),
        ]
        if affected_paths:
            display.append(BriefDisplayBlock(text=f"Affected paths: {', '.join(affected_paths[:5])}"))

        return PolicyDecision(
            tool_name="Shell",
            allowed=True,
            action=action,
            risk_level=risk_level,
            requires_approval=requires_approval,
            retryable=meta.retryable,
            idempotent=meta.idempotent,
            approval_mode=meta.approval_mode,
            description=f"Run shell command `{command}`",
            reason=brief_reason,
            display=display,
            extras={"affected_paths": affected_paths},
        )

    def _decide_file_write(
        self,
        arguments: dict[str, Any],
        meta: ToolPolicyMeta,
        *,
        edit: bool,
    ) -> PolicyDecision:
        path = str(arguments.get("path", "")).strip()
        workspace_path = self._is_workspace_path(path)
        action = ApprovalActions.EDIT_WORKSPACE_FILE if edit else ApprovalActions.WRITE_WORKSPACE_FILE
        risk_level = meta.risk_level
        if path and not workspace_path:
            action = (
                ApprovalActions.EDIT_OUTSIDE_WORKSPACE_FILE
                if edit
                else ApprovalActions.WRITE_OUTSIDE_WORKSPACE_FILE
            )
            risk_level = "critical"

        verb = "Edit" if edit else "Write"
        return PolicyDecision(
            tool_name="StrReplaceFile" if edit else "WriteFile",
            allowed=True,
            action=action,
            risk_level=risk_level,
            requires_approval=True,
            retryable=meta.retryable,
            idempotent=meta.idempotent,
            approval_mode=meta.approval_mode,
            description=f"{verb} file `{path}`",
            reason="file mutation changes workspace state",
        )

    def _decide_fetch(
        self,
        arguments: dict[str, Any],
        meta: ToolPolicyMeta,
    ) -> PolicyDecision:
        url = str(arguments.get("url", "")).strip()
        host = urlparse(url).netloc or url
        return PolicyDecision(
            tool_name="FetchURL",
            allowed=True,
            action=ApprovalActions.NETWORK_FETCH_EXTERNAL,
            risk_level=meta.risk_level,
            requires_approval=meta.requires_approval,
            retryable=meta.retryable,
            idempotent=meta.idempotent,
            approval_mode=meta.approval_mode,
            description=f"Fetch external URL `{host}`",
            reason="network request to an external host",
            display=[BriefDisplayBlock(text=f"URL: {url}")],
        )

    def _is_workspace_path(self, path: str) -> bool:
        if not path:
            return True
        try:
            candidate = KaosPath(path).expanduser().canonical()
        except Exception:
            return False
        return is_within_workspace(
            candidate,
            self._runtime.builtin_args.USTC_CODE_WORK_DIR,
            self._runtime.additional_dirs,
        )

    @staticmethod
    def _extract_paths_from_command(command: str) -> list[str]:
        try:
            tokens = shlex.split(command)
        except ValueError:
            tokens = command.split()
        paths: list[str] = []
        for token in tokens[1:]:
            if token.startswith("-") or token in {"&&", "||", "|", ";"}:
                continue
            if "/" in token or token.startswith(".") or token.startswith("~"):
                if token not in paths:
                    paths.append(token)
        return paths

    @staticmethod
    def _max_risk(current: RiskLevel, new: RiskLevel) -> RiskLevel:
        order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
        return new if order[new] > order[current] else current
