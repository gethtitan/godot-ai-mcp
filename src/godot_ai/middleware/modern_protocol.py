"""Reject legacy negotiation before the SDK commits any protocol session."""

from fastmcp.server.middleware import Middleware
from mcp.shared.exceptions import MCPError


class ModernProtocolOnly(Middleware):
    async def on_initialize(self, context, call_next):
        raise MCPError(
            -32022,
            "Upgrade the client to MCP 2026-07-28 and use server/discover.",
            data={
                "supported": ["2026-07-28"],
                "requested": context.message.params.protocol_version,
            },
        )

    async def on_notification(self, context, call_next):
        # The modern protocol uses request streams for progress and cancellation.
        return None
