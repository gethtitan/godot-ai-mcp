"""One SDK backend listen stream per frontend subscription, with scoped IDs."""

from fastmcp.server.middleware import Middleware
from mcp.shared.subscriptions import SUBSCRIPTION_ID_META_KEY, event_to_notification
from mcp.types import (
    SubscriptionsAcknowledgedNotification,
    SubscriptionsAcknowledgedNotificationParams,
    SubscriptionsListenRequestParams,
    SubscriptionsListenResult,
)


class AttachSubscriptions(Middleware):
    def __init__(self, backend_client, ensure_ready):
        self.backend_client = backend_client
        self.ensure_ready = ensure_ready

    async def on_request(self, context, call_next):
        if context.method != "subscriptions/listen":
            return await call_next(context)
        params = SubscriptionsListenRequestParams.model_validate(context.message)
        await self.ensure_ready()
        ctx = context.fastmcp_context
        # FastMCP's display ID is stringified. The SDK context retains the
        # original JSON-RPC ID type required by subscription demultiplexing.
        request_id = ctx.request_context._srctx.request_id
        meta = {SUBSCRIPTION_ID_META_KEY: request_id}
        # The context managers close the individual HTTP SSE stream on cancel;
        # no other subscriber or in-flight tool shares this transport.
        async with self.backend_client() as client:
            async with client.listen(
                tools_list_changed=params.notifications.tools_list_changed is True,
            ) as sub:
                await ctx.session.send_notification(
                    SubscriptionsAcknowledgedNotification(
                        params=SubscriptionsAcknowledgedNotificationParams(
                            notifications=sub.honored,
                            _meta=meta,
                        ),
                    ),
                    related_request_id=request_id,
                )
                async for event in sub:
                    await ctx.session.send_notification(
                        event_to_notification(event, meta),
                        related_request_id=request_id,
                    )
        return SubscriptionsListenResult(_meta=meta)
