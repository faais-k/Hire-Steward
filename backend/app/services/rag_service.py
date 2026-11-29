"""Alias module re-exporting CandidateTruthRAG and RAGResponse from rag_retrieval."""

from backend.app.services.rag_retrieval import (
    CandidateTruthRAG,
    RAGProvenanceItem,
    RAGResponse,
    format_fact_claim,
    mask_confidential_and_pii,
    rag_service,
)

__all__ = [
    "CandidateTruthRAG",
    "RAGProvenanceItem",
    "RAGResponse",
    "format_fact_claim",
    "mask_confidential_and_pii",
    "rag_service",
]
