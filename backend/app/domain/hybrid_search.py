"""Hybrid Lexical & Semantic Matching Engine using Reciprocal Rank Fusion (FR-30).

Enforces:
1. Multi-channel retrieval combining:
   - Channel 1: BM25 Lexical text ranking (k1=1.5, b=0.75).
   - Channel 2: Dense semantic vector similarity (cosine similarity).
   - Channel 3: Skill keyword overlap ranking.
2. Reciprocal Rank Fusion (RRF k=60) combining ranked lists:
   RRF(d) = sum_c ( w_c / (60 + rank_c(d)) )
3. Graceful fallback to lexical + skill overlap when vector embeddings are unavailable.
4. Pure deterministic local execution without network calls or external dependencies.
"""

from __future__ import annotations

from collections import Counter
import math
from typing import Any, Mapping, Sequence

from backend.app.domain.job_matching import (
    CANONICAL_SKILL_SYNONYMS,
    normalize_text_tokens,
    symbol_safe_match,
)
from backend.app.services.vector_store import cosine_similarity


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[str]],
    k: int = 60,
    weights: Sequence[float] | None = None,
) -> list[tuple[str, float]]:
    """Combine multiple ranked lists of document identifiers using Reciprocal Rank Fusion.

    Formula:
        RRF(d) = sum_{c} ( w_c / (k + rank_c(d)) )
        where rank is 1-indexed.

    Args:
        ranked_lists: List of ordered document IDs from each retrieval channel.
        k: Smoothing constant, defaults to 60 as per specification.
        weights: Optional channel weights (default 1.0 each).

    Returns:
        List of (doc_id, rrf_score) sorted in descending order of RRF score.
    """
    if not ranked_lists:
        return []

    channel_weights = list(weights) if weights is not None else [1.0] * len(ranked_lists)
    if len(channel_weights) < len(ranked_lists):
        channel_weights.extend([1.0] * (len(ranked_lists) - len(channel_weights)))

    scores: dict[str, float] = {}

    for c_idx, r_list in enumerate(ranked_lists):
        w = channel_weights[c_idx]
        for rank, doc_id in enumerate(r_list, start=1):
            contrib = w / (k + rank)
            scores[doc_id] = scores.get(doc_id, 0.0) + contrib

    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return [(doc_id, round(score, 8)) for doc_id, score in sorted_scores]


class BM25Ranker:
    """Okapi BM25 Lexical Ranking Engine (k1=1.5, b=0.75)."""

    def __init__(
        self,
        corpus: Mapping[str, str],
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        """Initialize BM25 index with a mapping of {doc_id: text}."""
        self.k1 = k1
        self.b = b
        self.doc_ids = list(corpus.keys())
        self.doc_count = len(self.doc_ids)

        self.doc_tokens: dict[str, list[str]] = {}
        self.doc_lengths: dict[str, int] = {}
        self.doc_term_freqs: dict[str, Counter[str]] = {}
        self.doc_freqs: Counter[str] = Counter()

        total_length = 0
        for doc_id, text in corpus.items():
            tokens = normalize_text_tokens(text)
            self.doc_tokens[doc_id] = tokens
            doc_len = len(tokens)
            self.doc_lengths[doc_id] = doc_len
            total_length += doc_len

            tf = Counter(tokens)
            self.doc_term_freqs[doc_id] = tf
            for term in tf:
                self.doc_freqs[term] += 1

        self.avg_doc_len = (total_length / self.doc_count) if self.doc_count > 0 else 0.0

    def score_document(self, doc_id: str, query_tokens: Sequence[str]) -> float:
        """Compute BM25 score for a single document against query tokens."""
        if doc_id not in self.doc_term_freqs or self.doc_count == 0 or self.avg_doc_len == 0.0:
            return 0.0

        doc_len = self.doc_lengths[doc_id]
        tf = self.doc_term_freqs[doc_id]
        score = 0.0

        for q in query_tokens:
            if q not in tf:
                continue

            # Inverted Document Frequency (IDF) with Robertson-Spärck Jones smoothing
            n_q = self.doc_freqs.get(q, 0)
            idf = math.log(1.0 + (self.doc_count - n_q + 0.5) / (n_q + 0.5))

            f = tf[q]
            denom = f + self.k1 * (1.0 - self.b + self.b * (doc_len / self.avg_doc_len))
            score += idf * (f * (self.k1 + 1.0)) / denom

        return score

    def rank(self, query: str, top_k: int | None = None) -> list[tuple[str, float]]:
        """Rank corpus documents for query string.

        Returns list of (doc_id, score) sorted descending by BM25 score.
        """
        query_tokens = normalize_text_tokens(query)
        if not query_tokens or self.doc_count == 0:
            return [(doc_id, 0.0) for doc_id in self.doc_ids[:top_k]]

        scored = [
            (doc_id, round(self.score_document(doc_id, query_tokens), 6))
            for doc_id in self.doc_ids
        ]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k] if top_k is not None else scored


class SkillOverlapRanker:
    """Ranks documents by candidate skill coverage and synonym-aware keyword overlap."""

    def __init__(self, corpus: Mapping[str, str]) -> None:
        self.corpus = corpus

    def rank(self, candidate_skills: Sequence[str], top_k: int | None = None) -> list[tuple[str, float]]:
        """Rank documents by how many candidate skills match text."""
        if not candidate_skills or not self.corpus:
            return [(doc_id, 0.0) for doc_id in list(self.corpus.keys())[:top_k]]

        scored: list[tuple[str, float]] = []
        total_skills = len(candidate_skills)

        for doc_id, text in self.corpus.items():
            matched_count = 0
            for skill in candidate_skills:
                if symbol_safe_match(skill, text):
                    matched_count += 1
            ratio = (matched_count / total_skills) if total_skills > 0 else 0.0
            scored.append((doc_id, round(ratio, 4)))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k] if top_k is not None else scored


class HybridSearchEngine:
    """Coordinator combining BM25, dense embeddings, and skill overlap via RRF."""

    def __init__(self, k_rrf: int = 60) -> None:
        self.k_rrf = k_rrf

    def search(
        self,
        query: str,
        corpus: Mapping[str, str],
        candidate_skills: Sequence[str] | None = None,
        query_embedding: list[float] | None = None,
        corpus_embeddings: Mapping[str, list[float]] | None = None,
        channel_weights: Mapping[str, float] | None = None,
        top_k: int = 50,
        dense_scores: Mapping[str, float] | None = None,
    ) -> list[dict[str, Any]]:
        """Perform hybrid search over corpus.

        Channels:
        - BM25: Text ranking on query.
        - Dense: Vector cosine similarity (if query_embedding and corpus_embeddings present).
        - Skills: Skill keyword overlap (if candidate_skills provided).
        Fuses via Reciprocal Rank Fusion (k=60).
        """
        weights = dict(channel_weights or {"bm25": 1.0, "dense": 1.0, "skills": 1.0})

        # Channel 1: BM25 Lexical
        bm25_ranker = BM25Ranker(corpus)
        bm25_scored = bm25_ranker.rank(query)
        bm25_ranked_ids = [doc_id for doc_id, _ in bm25_scored]

        active_ranked_lists: list[list[str]] = [bm25_ranked_ids]
        active_weights: list[float] = [weights.get("bm25", 1.0)]

        # Channel 2: Dense semantic (if available)
        dense_scored_map = {key: score for key, score in (dense_scores or {}).items() if key in corpus}
        if dense_scores is None and query_embedding and corpus_embeddings:
            dense_scored_map = {key: cosine_similarity(query_embedding, emb) for key, emb in corpus_embeddings.items()}
        if dense_scored_map:
            dense_ranked_ids = sorted(dense_scored_map, key=lambda key: (-dense_scored_map[key], key))
            active_ranked_lists.append(dense_ranked_ids)
            active_weights.append(weights.get("dense", 1.0))

        # Channel 3: Skill Overlap (if available)
        skill_scored_map: dict[str, float] = {}
        if candidate_skills:
            skill_ranker = SkillOverlapRanker(corpus)
            skill_scored = skill_ranker.rank(candidate_skills)
            skill_ranked_ids = [doc_id for doc_id, _ in skill_scored]
            skill_scored_map = dict(skill_scored)

            active_ranked_lists.append(skill_ranked_ids)
            active_weights.append(weights.get("skills", 1.0))

        # Reciprocal Rank Fusion
        fused = reciprocal_rank_fusion(active_ranked_lists, k=self.k_rrf, weights=active_weights)
        bm25_map = dict(bm25_scored)

        results: list[dict[str, Any]] = []
        for doc_id, rrf_score in fused[:top_k]:
            results.append({
                "doc_id": doc_id,
                "rrf_score": rrf_score,
                "bm25_score": bm25_map.get(doc_id, 0.0),
                "dense_score": dense_scored_map.get(doc_id),
                "skill_overlap_ratio": skill_scored_map.get(doc_id),
            })

        return results
