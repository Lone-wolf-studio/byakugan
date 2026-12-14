"""Static discovery of FastAPI path operations."""

from .routes_crawler import extract_fastapi_routes

__all__ = ["extract_fastapi_routes"]
