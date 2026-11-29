"""Data Portability API route re-export alias (Milestone 2 - Feature 7)."""

from __future__ import annotations

from backend.app.api.routes.data_portability import (
    ImportCommitRequest,
    commit_import,
    export_data,
    preview_import,
    router,
    router as data_portability_router,
    router as portability_router,
)

__all__ = [
    "ImportCommitRequest",
    "commit_import",
    "export_data",
    "preview_import",
    "router",
    "data_portability_router",
    "portability_router",
]
