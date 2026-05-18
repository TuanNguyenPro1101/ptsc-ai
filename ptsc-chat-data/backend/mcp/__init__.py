"""ORCA MCP Gateway package.

Feature-flagged: only active when MCP_GATEWAY_ENABLED=true in config.
Mount point: /mcp/v1/ (FastAPI sub-application via app.mount).

See ADR-015 for architecture and ADR-014 for capability registry.
"""
