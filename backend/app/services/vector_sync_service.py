"""Alias module re-exporting VectorSyncService and PersistentVectorStore from vector_store."""

from backend.app.services.vector_store import (
    DEFAULT_EMBEDDING_DIM,
    DEFAULT_EMBEDDING_MODEL,
    PersistentVectorStore,
    VectorSyncService,
    cosine_similarity,
    generate_deterministic_embedding,
    get_default_vector_store_dir,
    vector_store,
    vector_sync_service,
)

__all__ = [
    "DEFAULT_EMBEDDING_DIM",
    "DEFAULT_EMBEDDING_MODEL",
    "PersistentVectorStore",
    "VectorSyncService",
    "cosine_similarity",
    "generate_deterministic_embedding",
    "get_default_vector_store_dir",
    "vector_store",
    "vector_sync_service",
]
