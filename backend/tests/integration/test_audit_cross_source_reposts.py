"""Verify the job detail response shows a possible repost without merging it."""

from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.app.db.models import DiscoveryRun, EmployerSubscription, JobPosting, JobPostingSnapshot
from backend.app.services.job_identity import possible_cross_source_reposts
from backend.tests.integration.test_data_preservation_operational_acceptance import IsolatedInstance, local_headers


_DESCRIPTION = (
    "Design data contracts, maintain ingestion pipelines, review schema migrations and improve "
    "operational dashboards for streaming datasets. Meet with the analytics and infrastructure teams "
    "weekly to review recovery procedures and document the resulting changes."
)


def add_posting(session, provider, name, title, location, description):
    subscription = EmployerSubscription(
        id=str(uuid4()), source_name=provider, display_name=name, employer_handle=provider + "-" + uuid4().hex[:12],
    )
    session.add(subscription)
    session.flush()
    run = DiscoveryRun(id=str(uuid4()), subscription_id=subscription.id)
    session.add(run)
    session.flush()
    digest = sha256(description.encode()).hexdigest()
    posting = JobPosting(id=str(uuid4()), subscription_id=subscription.id, posting_id="role-41",
                         current_raw_hash=digest, last_seen_run_id=run.id)
    session.add(posting)
    session.flush()
    session.add(JobPostingSnapshot(
        id=str(uuid4()), posting_id=posting.id, subscription_id=subscription.id, run_id=run.id,
        source_raw_hash=digest, title=title, location=location, description_plain=description,
    ))
    return posting.id


def test_discovery_detail_shows_a_non_merging_repost_hint():
    instance = IsolatedInstance("cross_source_reposts")
    try:
        with instance.factory.begin() as session:
            first = add_posting(session, "greenhouse", "North Harbour", "Data Platform Engineer",
                                "Dublin, Ireland", _DESCRIPTION)
            repost = add_posting(session, "lever", "North-Harbour", "DATA PLATFORM ENGINEER",
                                 "Dublin Ireland", _DESCRIPTION + " Apply through this board.")
            add_posting(session, "ashby", "North Harbour", "Senior Data Platform Engineer",
                        "Dublin, Ireland", _DESCRIPTION)
        response = instance.client.get(f"/api/v1/jobs/{first}", headers=local_headers())
        assert response.status_code == 200
        clues = response.json()["possible_reposts"]
        assert [clue["posting_id"] for clue in clues] == [repost]
        assert clues[0]["source_name"] == "lever"
        assert clues[0]["description_similarity"] >= 0.8
        with instance.factory() as session:
            assert len(list(session.scalars(select(JobPosting.id)))) == 3
    finally:
        instance.cleanup()


@pytest.mark.parametrize("split", ["development", "test"])
def test_repost_evaluation_covers_30_positives_and_50_negatives(split):
    corpus = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "repost_evaluation.json").read_text(encoding="utf-8")
    )[split]
    vocab = "Support the finance reporting team by reconciling vendor payments and recording invoice approvals."
    instance = IsolatedInstance(f"repost_{split}")
    try:
        evaluation = []
        with instance.factory.begin() as session:
            for index, (title, location, text) in enumerate(corpus):
                name = f"North Coast {index}"
                target = add_posting(session, "greenhouse", name, title, location, text)
                nearby_description = vocab
                variants = (
                    text + " Read the careers page.",
                    "See this opportunity. " + text,
                    text.replace(" and ", " & ", 1).replace(". ", ".\n\n"),
                )
                if split == "test":
                    first, _, second = text.partition(". ")
                    variants = (text.casefold(), second + " " + first + ".", text + " Apply by Friday.")
                    nearby_description = first + ". " + vocab
                positives = {
                    add_posting(session, provider, name.upper(), title.upper(), location.replace(",", ""), variation)
                    for provider, variation in zip(("lever", "ashby", "lever"), variants, strict=True)
                }
                negatives = {
                    add_posting(session, "ashby", name, "Lead " + title, location, text),
                    add_posting(session, "lever", name, title, "Other location", text),
                    add_posting(session, "lever", name, title, location, nearby_description),
                    add_posting(session, "lever", f"Unrelated employer {index}", title, location, text),
                    add_posting(session, "greenhouse", name, title, location, text),
                }
                evaluation.append((target, positives, negatives))
        with instance.factory() as session:
            matched = false_positives = total_positives = total_negatives = 0
            for target, positives, negatives in evaluation:
                job = session.get(JobPosting, target)
                snapshot = session.scalar(select(JobPostingSnapshot).where(JobPostingSnapshot.posting_id == target))
                board = session.get(EmployerSubscription, job.subscription_id)
                found = {item["posting_id"] for item in possible_cross_source_reposts(session, job, snapshot, board)}
                matched += len(found & positives)
                false_positives += len(found & negatives)
                total_positives += len(positives)
                total_negatives += len(negatives)
        assert (total_positives, total_negatives) == (30, 50)
        print(f"{split}: {matched}/{total_positives} reposts, {false_positives}/{total_negatives} false positives")
        assert matched >= (total_positives if split == "development" else 24)
        assert false_positives == 0
    finally:
        instance.cleanup()
