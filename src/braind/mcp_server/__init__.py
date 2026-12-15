"""Model Context Protocol (MCP) server exposing LATTICE-BRAIN tools and `brain://` resources."""

from .server import create_mcp_server

__all__ = ["create_mcp_server"]
