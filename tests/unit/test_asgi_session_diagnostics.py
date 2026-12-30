"""Modern HTTP keeps access controls and rejects the retired SSE transport."""

import pytest

from godot_ai.transport.origin_guard import LocalhostOnlyHTTPMiddleware
from godot_ai.transport.security import BoundedHTTPMiddleware, CapabilityAuthMiddleware
from tests.conftest import create_test_server as create_server


def test_modern_http_preserves_access_controls_and_app_state():
    server = create_server()
    app = server.http_app(transport="streamable-http")
    assert isinstance(app, LocalhostOnlyHTTPMiddleware)
    assert isinstance(app.app, CapabilityAuthMiddleware)
    assert isinstance(app.app.app, BoundedHTTPMiddleware)
    assert app.state is app.app.app.app.state


def test_retired_sse_transport_requires_upgrade():
    server = create_server()
    with pytest.raises(ValueError, match="2026-07-28"):
        server.http_app(transport="sse")
