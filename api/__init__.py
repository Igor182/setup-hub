"""Servidor local FastAPI (REST + WebSockets) para comunicação Backend <-> UI."""

from .server import app, create_app

__all__ = ["app", "create_app"]
