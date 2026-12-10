"""Compatibility alias for python/gitbills/mcp.py (GitBills stdio MCP server)."""
from .mcp import (
    MCP_CORE_TOOLS,
    MCP_CORE_TOOL_NAMES,
    MCP_TOOLS,
    MCP_TOOLSETS,
    MCP_VERSIONS,
    handle_mcp_message,
    resolveMcpTools,
    resolve_mcp_tools,
    serve_mcp,
)

__all__ = [
    'MCP_CORE_TOOLS',
    'MCP_CORE_TOOL_NAMES',
    'MCP_TOOLS',
    'MCP_TOOLSETS',
    'MCP_VERSIONS',
    'handle_mcp_message',
    'resolveMcpTools',
    'resolve_mcp_tools',
    'serve_mcp',
]
