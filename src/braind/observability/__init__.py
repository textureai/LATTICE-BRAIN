"""Local HTTP + SSE telemetry surface for operator inspection and Phase-4 T3 Brain Rail."""

from .http_server import create_telemetry_server

__all__ = ["create_telemetry_server"]
