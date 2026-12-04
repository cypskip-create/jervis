"""FastAPI Unified Control Center API and real-time SSE dashboard."""

from __future__ import annotations

from .server import create_app

__all__ = ["create_app"]
