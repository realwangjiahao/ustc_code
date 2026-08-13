from __future__ import annotations


class UstcCodeException(Exception):
    """Base exception class for USTC Code."""

    pass


class ConfigError(UstcCodeException, ValueError):
    """Configuration error."""

    pass


class AgentSpecError(UstcCodeException, ValueError):
    """Agent specification error."""

    pass


class InvalidToolError(UstcCodeException, ValueError):
    """Invalid tool error."""

    pass


class SystemPromptTemplateError(UstcCodeException, ValueError):
    """System prompt template error."""

    pass


class MCPConfigError(UstcCodeException, ValueError):
    """MCP config error."""

    pass


class MCPRuntimeError(UstcCodeException, RuntimeError):
    """MCP runtime error."""

    pass
