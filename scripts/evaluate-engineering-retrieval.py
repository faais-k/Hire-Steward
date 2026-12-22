"""Compare local retrieval variants on labeled passages from Hire-Steward source."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from statistics import mean
from time import perf_counter

from backend.app.domain.hybrid_search import BM25Ranker, reciprocal_rank_fusion
from backend.app.services.vector_store import cosine_similarity, generate_deterministic_embedding


# Each label names a real code passage. The questions use engineering role vocabulary.
PASSAGES = {
    "lease": ("backend/app/services/background_worker.py", "reap_zombies"),
    "submission": ("backend/app/services/submission_orchestrator.py", "issue_permit"),
    "vector-recovery": ("backend/app/services/vector_store.py", "check_and_recover_index"),
    "scope": ("backend/app/api/dependencies.py", "require_local_same_origin"),
    "discovery": ("backend/app/services/job_discovery.py", "verify_source_authorization_gate"),
    "source-facts": ("backend/app/services/candidate_evidence.py", "list_active_fact_sources"),
    "native-tools": ("backend/app/evaluation/native_tools.py", "run_native_tools"),
    "approval": ("backend/app/services/simulation_service.py", "load_authorized_packet"),
    "form-review": ("backend/app/api/routes/greenhouse_questions.py", "_checkpoint_view"),
    "worker-state": ("backend/app/services/standing_lever.py", "run_delivery"),
}
QUERIES = [
    ("Recover an abandoned background worker task when its lease expires.", "lease"),
    ("Commit submission write intent before releasing the one-use connector permit.", "submission"),
    ("Rebuild Chroma from canonical verified PostgreSQL facts after a damaged index.", "vector-recovery"),
    ("Restrict HTTP writes to the local application origin and reject forged hosts.", "scope"),
    ("Check enabled employer subscription, current terms, and discovery circuit breaker.", "discovery"),
    ("Keep the latest active document provenance and exclude superseded evidence.", "source-facts"),
    ("Validate function tool arguments and bound the number of calls across model turns.", "native-tools"),
    ("Recheck the candidate's explicit approval against the immutable reviewed packet.", "approval"),
    ("Show outstanding employer questions and stop use of stale Greenhouse form metadata.", "form-review"),
    ("Resume queued standing authorization delivery and expose an unknown provider outcome.", "worker-state"),
]


def passage(root: Path, filename: str, name: str) -> str:
    body = (root / filename).read_text(encoding="utf-8")
    function = next(node for node in ast.walk(ast.parse(body)) if isinstance(node, ast.FunctionDef) and node.name == name)
    excerpt = ast.get_source_segment(body, function) or ""
    return f"{filename}\n{name.replace('_', ' ')}\n{excerpt[:1200]}"


def metrics(rankings: list[list[str]]) -> dict[str, float]:
    positions = [rank.index(label) + 1 for rank, (_, label) in zip(rankings, QUERIES, strict=True)]
    return {
        "recall_at_3": round(mean(position <= 3 for position in positions), 3),
        "mrr": round(mean(1 / position for position in positions), 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--learned", action="store_true", help="Evaluate Chroma's hash-pinned MiniLM model on CPU.")
    opts = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    corpus = {label: passage(root, filename, name) for label, (filename, name) in PASSAGES.items()}
    lexical = BM25Ranker(corpus)
    hashed = {label: generate_deterministic_embedding(chunk) for label, chunk in corpus.items()}

    def ranks(embedded, embed):
        result = []
        for query, _ in QUERIES:
            vector = embed(query)
            result.append(sorted(embedded, key=lambda key: -cosine_similarity(vector, embedded[key])))
        return result

    start = perf_counter()
    lexical_matches = [lexical.rank(query) for query, _ in QUERIES]
    bm25 = [[key for key, _ in matches] for matches in lexical_matches]
    features = ranks(hashed, generate_deterministic_embedding)
    combined = [[key for key, _ in reciprocal_rank_fusion([left, right])]
                for left, right in zip(bm25, features, strict=True)]
    scoped = [list(dict.fromkeys([*(key for key, score in left if score > 0), *right]))
              for left, right in zip(lexical_matches, features, strict=True)]
    result = {"basis": "engineering source-code smoke corpus", "queries": len(QUERIES),
              "bm25": metrics(bm25), "hashed": metrics(features), "hybrid": metrics(combined),
              "lexical_first": metrics(scoped),
              "base_query_ms": round((perf_counter() - start) * 1000, 1)}
    if opts.learned:
        from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2

        # Leave the operator's global cache untouched. Chroma checks its pinned SHA before extraction.
        ONNXMiniLM_L6_V2.DOWNLOAD_PATH = root / "test-results" / "retrieval-minilm-cache"
        model = ONNXMiniLM_L6_V2(preferred_providers=["CPUExecutionProvider"])
        start = perf_counter()
        vectors = dict(zip(corpus, model(list(corpus.values())), strict=True))
        result["learned_setup_seconds"] = round(perf_counter() - start, 3)
        start = perf_counter()
        queries = model([query for query, _ in QUERIES])
        learned = [sorted(vectors, key=lambda key: -cosine_similarity(list(vector), list(vectors[key]))) for vector in queries]
        result["learned"] = metrics(learned)
        result["learned_query_ms"] = round((perf_counter() - start) * 1000, 1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
