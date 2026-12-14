"""A small labeled retrieval comparison over canonical facts and real Chroma."""

from statistics import mean
from time import perf_counter

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.db.models import CandidateFact
from backend.app.domain.hybrid_search import BM25Ranker
from backend.app.services.rag_retrieval import CandidateTruthRAG
from backend.app.services.vector_store import PersistentVectorStore
from backend.tests.sqlite_fixtures import load_migrated_sqlite_schema


def test_scoped_retrieval_quality_and_index_reopen(tmp_path):
    engine = create_engine("sqlite+pysqlite://")
    load_migrated_sqlite_schema(engine)
    path = tmp_path / "vectors"
    store = PersistentVectorStore(path)
    rag = CandidateTruthRAG(store)
    examples = [
        ("api", {"name": "Ingestion API", "technologies": ["Python", "FastAPI"]}),
        ("queue", {"name": "Worker recovery", "technologies": ["Redis", "PostgreSQL"]}),
        ("ui", {"name": "Accessible React workbench", "technologies": ["TypeScript", "Playwright"]}),
    ]
    corpus = {key: str(value) for key, value in examples}
    labels = [("Python FastAPI APIs", "api"), ("Redis recovery workers", "queue"), ("React Playwright", "ui")]
    baseline_recall, baseline_rr, scoped_recall, scoped_rr, latency = [], [], [], [], []
    try:
        with Session(engine) as session:
            for index, (key, value) in enumerate(examples, 1):
                session.add(CandidateFact(
                    id=key, fact_type="PROJECT", value_json=value, value_hash=f"{index:064x}",
                    verification_state="USER_VERIFIED",
                ))
            session.add(CandidateFact(
                id="conflict", fact_type="PROJECT", value_json={"name": "Python", "technologies": ["Kotlin"]},
                value_hash="e" * 64, verification_state="CONFLICTED",
            ))
            session.commit()
            for query, expected in labels:
                start = perf_counter()
                actual = rag.query_and_synthesize(session, query, top_k=2, permitted_fact_ids=set(corpus) | {"conflict"})
                latency.append((perf_counter() - start) * 1000)
                assert actual.status == "GROUNDED" and expected in actual.fact_ids
                assert "conflict" not in actual.fact_ids
                scoped_recall.append(int(expected in actual.fact_ids))
                scoped_rr.append(1 / (actual.fact_ids.index(expected) + 1))
                baseline = [key for key, score in BM25Ranker(corpus).rank(query, top_k=2) if score > 0]
                baseline_recall.append(int(expected in baseline))
                baseline_rr.append(1 / (baseline.index(expected) + 1) if expected in baseline else 0)
            missing = rag.query_and_synthesize(session, "zoological ornithology", permitted_fact_ids=set(corpus))
            assert missing.status == "INSUFFICIENT_DATA" and not missing.fact_ids
            assert not rag.query_and_synthesize(session, "Python", permitted_fact_ids={"queue"}).fact_ids
            session.delete(session.get(CandidateFact, "api"))
            session.commit()
            store.close()
            store = PersistentVectorStore(path)
            after_restart = CandidateTruthRAG(store)
            assert not after_restart.query_and_synthesize(session, "Python", permitted_fact_ids={"api"}).fact_ids
            assert after_restart.query_and_synthesize(session, "Redis", permitted_fact_ids={"queue"}).fact_ids == ["queue"]
        print(
            f"label_count={len(labels)} BM25_recall@2={mean(baseline_recall):.2f} BM25_MRR={mean(baseline_rr):.2f} "
            f"hybrid_recall@2={mean(scoped_recall):.2f} hybrid_MRR={mean(scoped_rr):.2f} "
            f"hybrid_ms={[round(value, 1) for value in latency]}"
        )
        assert mean(scoped_recall) >= mean(baseline_recall)
    finally:
        store.close()
        engine.dispose()
