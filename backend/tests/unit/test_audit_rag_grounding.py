"""Synthetic named-topic questions used to measure grounding and abstention."""

import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from backend.app.services.candidate_evidence import create_fact
from backend.app.services.rag_retrieval import CandidateTruthRAG
from backend.app.services.vector_store import PersistentVectorStore
from backend.tests.evidence_fixtures import seed_legacy_verified_fact
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


TOPICS = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "rag_grounding_topics.json").read_text(encoding="utf-8")
)
QUESTIONS = (
    "What experience do you have with {}?",
    "Tell me about your work with {}.",
    "Describe your experience with {}.",
    "Have you used {}?",
    "Which work involved {}?",
)


@pytest.fixture(scope="module")
def corpus(request, tmp_path_factory):
    split = request.param
    engine = create_migrated_sqlite_engine()
    store = PersistentVectorStore(storage_dir=tmp_path_factory.mktemp(f"grounding-{split}"))
    try:
        with Session(engine) as session:
            evidence = {}
            for supported, _, text in TOPICS[split]:
                fact = create_fact(session, "PROJECT", {"name": supported, "description": text})
                seed_legacy_verified_fact(session, fact.id)
                evidence[supported] = fact.id
            session.commit()
            yield session, CandidateTruthRAG(store=store), evidence
    finally:
        store.close()
        engine.dispose()


def parameters():
    for split, examples in TOPICS.items():
        for index, (supported, unsupported, _) in enumerate(examples, 1):
            for pattern_id, pattern in enumerate(QUESTIONS, 1):
                yield pytest.param(split, pattern.format(supported), supported,
                                   id=f"{split}-answerable-{index:02}-{pattern_id}")
                yield pytest.param(split, pattern.format(unsupported), None,
                                   id=f"{split}-unanswerable-{index:02}-{pattern_id}")


@pytest.mark.parametrize(("corpus", "question", "supported"), parameters(), indirect=["corpus"])
def test_query_requires_support_for_named_topic(corpus, question, supported):
    session, rag, evidence = corpus
    response = rag.query_and_synthesize(session, question)
    if supported is None:
        assert response.status == "INSUFFICIENT_DATA"
        assert response.answer == ""
        assert response.evidence_gaps
        assert response.fact_ids == []
    else:
        assert response.status == "GROUNDED"
        assert response.fact_ids == [evidence[supported]]
