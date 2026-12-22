"""Evaluate local candidate-evidence retrieval with explicit relevance labels."""

import argparse
import csv
import json
import math
from pathlib import Path
from random import Random
from statistics import mean
from time import perf_counter

from backend.app.domain.hybrid_search import BM25Ranker, reciprocal_rank_fusion
from backend.app.services.rag_retrieval import _grounded_texts
from backend.app.services.vector_store import cosine_similarity, generate_deterministic_embedding


def query_metrics(ranking, relevant, k):
    if not relevant:
        return {"abstained": float(not ranking)}
    positions = [index for index, identifier in enumerate(ranking, 1) if identifier in relevant]
    hits = [index for index in positions if index <= k]
    ideal = sum(1 / math.log2(index + 1) for index in range(1, min(k, len(relevant)) + 1))
    return {
        "precision_at_k": len(hits) / k,
        "recall_at_k": len(hits) / len(relevant),
        "mrr": 1 / positions[0] if positions else 0.0,
        "ndcg_at_k": sum(1 / math.log2(index + 1) for index in hits) / ideal,
    }


def paired_mrr_interval(runs, baseline):
    differences = [row["mrr"] - reference["mrr"] for row, reference in zip(runs, baseline, strict=True)
                   if "mrr" in reference]
    if not differences:
        return None
    rng = Random(42)
    samples = sorted(mean(rng.choices(differences, k=len(differences))) for _ in range(2000))
    return {"difference": mean(differences), "ci_95": [samples[50], samples[1950]]}


def evaluate(corpus, queries, k):
    bm25 = BM25Ranker(corpus)
    embeddings = {key: generate_deterministic_embedding(document) for key, document in corpus.items()}
    timings = {"bm25": 0.0, "hashed": 0.0, "hybrid": 0.0, "lexical_grounding": 0.0}
    scores = {method: [] for method in timings}
    for query, relevant in queries:
        start = perf_counter()
        lexical = [key for key, score in bm25.rank(query) if score > 0]
        timings["bm25"] += perf_counter() - start
        start = perf_counter()
        vector = generate_deterministic_embedding(query)
        similarities = [(key, cosine_similarity(vector, value)) for key, value in embeddings.items()]
        hashed = [key for key, score in sorted(similarities, key=lambda hit: (-hit[1], hit[0])) if score > 0]
        timings["hashed"] += perf_counter() - start
        start = perf_counter()
        hybrid = [key for key, _ in reciprocal_rank_fusion([lexical, hashed])]
        timings["hybrid"] += perf_counter() - start
        start = perf_counter()
        grounded, _ = _grounded_texts(query, corpus, 0.8)
        timings["lexical_grounding"] += perf_counter() - start
        for method, ranking in (
            ("bm25", lexical), ("hashed", hashed), ("hybrid", hybrid),
            ("lexical_grounding", [key for key, _ in grounded]),
        ):
            scores[method].append(query_metrics(ranking, relevant, k))
    return {
        method: {
            **{metric: mean(row[metric] for row in rows if metric in row)
               for metric in sorted({key for row in rows for key in row})},
            "query_ms": (elapsed + (timings["bm25"] + timings["hashed"] if method == "hybrid" else 0))
            * 1000 / len(queries),
            "mrr_vs_bm25": paired_mrr_interval(rows, scores["bm25"]),
        }
        for (method, rows), elapsed in zip(scores.items(), timings.values(), strict=True)
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--corpus", type=Path, help="Local JSON object mapping evidence IDs to passage text")
    parser.add_argument("--labels", type=Path, help="Local CSV columns query,relevant_ids. Join multiple IDs with |.")
    parser.add_argument("-k", type=int, default=3)
    args = parser.parse_args()
    if args.k < 1:
        parser.error("k must be positive")
    if args.synthetic:
        if args.corpus or args.labels:
            parser.error("Select the synthetic dataset or a labeled local corpus")
        fixture = Path(__file__).resolve().parents[1] / "backend/tests/fixtures/rag_grounding_topics.json"
        examples = json.loads(fixture.read_text(encoding="utf-8"))["evaluation"]
        corpus = {label: text for label, _, text in examples}
        queries = [(label, {label}) for label, _, _ in examples] + [(other, set()) for _, other, _ in examples]
        basis = "synthetic candidate-evidence passages"
    else:
        if not args.corpus or not args.labels:
            parser.error("Provide both the approved local corpus and its human relevance judgments")
        corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
        with args.labels.open(encoding="utf-8-sig", newline="") as handle:
            queries = [(row["query"].strip(), {identifier.strip() for identifier in row["relevant_ids"].split("|")
                                               if identifier.strip()}) for row in csv.DictReader(handle)]
        if len({query.casefold() for query, _ in queries}) < 50:
            parser.error("Require at least 50 distinct human-labeled queries for candidate-quality evaluation")
        basis = "user-supplied local relevance judgments"
    if any(not query or not relevant <= corpus.keys() for query, relevant in queries):
        parser.error("Each question and relevance ID must refer to the supplied corpus")
    print(json.dumps({
        "basis": basis, "queries": len(queries), "answerable_queries": sum(bool(relevant) for _, relevant in queries),
        "documents": len(corpus), "k": args.k, "methods": evaluate(corpus, queries, args.k),
    }, indent=2))


if __name__ == "__main__":
    main()
