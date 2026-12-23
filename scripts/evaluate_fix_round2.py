"""Evaluate round-two synthetic splits. Run dev before the one-shot test."""
from collections import Counter
from hashlib import sha256
import json
from math import sqrt
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import RLock
from types import ModuleType
from unittest.mock import patch

from sqlalchemy.orm import Session

from backend.app.db.models import CandidateFact, DiscoveryRun, EmployerSubscription, JobPosting, JobPostingSnapshot
from backend.app.services import job_identity, rag_retrieval
from backend.app.services.vector_store import PersistentVectorStore
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine

BASELINE = "1c2f592400e3f3413fece5fd7d5870a9d18ec182"
DATA = Path(__file__).with_name("fix_round2_cases.json")
GRID = (.60, .65, .70, .75, .80, .85, .90, .95)
BASELINE_SCORE = .80


def load_baseline(module):
    loaded = ModuleType(f"round2_baseline_{module}")
    sys.modules[loaded.__name__] = loaded
    source = subprocess.check_output(["git", "show", f"{BASELINE}:backend/app/services/{module}.py"])
    exec(compile(source, module, "exec"), loaded.__dict__)
    return loaded


def proportion(k, n):
    if not n:
        return {"count": [k, n], "percent": None, "wilson_95": None}
    p = k / n
    z = 1.95996398454
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    radius = z * sqrt(p * (1-p) / n + z*z / (4*n*n)) / denominator
    return {"count": [k, n], "percent": round(100*p, 1),
            "wilson_95": [round(100*max(0, center-radius), 1), round(100*min(1, center+radius), 1)]}


def post(session, key, provider, employer, title, place, description, team=None):
    subscription = EmployerSubscription(id=key, source_name=provider, display_name=employer, employer_handle=key)
    session.add(subscription)
    session.flush()
    run = DiscoveryRun(id=key, subscription_id=key)
    session.add(run)
    session.flush()
    digest = sha256(description.encode()).hexdigest()
    posting = JobPosting(id=key, subscription_id=key, posting_id=key, current_raw_hash=digest,
                         last_seen_run_id=key, lifecycle_status="ACTIVE")
    session.add(posting)
    session.flush()
    snapshot = JobPostingSnapshot(id=key, posting_id=key, subscription_id=key, run_id=key, source_raw_hash=digest,
                                   title=title, location=place, description_plain=description, team=team)
    session.add(snapshot)
    return posting, snapshot, subscription


def repost_rows(rows, module, thresholds):
    engine = create_migrated_sqlite_engine()
    try:
        with Session(engine) as session:
            groups = []
            for i, (title, equivalent_title, place, body, paraphrase, other_role, shared) in enumerate(rows):
                name = f"Imaginary Employer {i}"
                target = post(session, f"target-{i}", "greenhouse", name, title, place, f"{body} {shared}", "delivery")
                positives = {
                    post(session, f"p1-{i}", "lever", name, title, place, f"{shared} {paraphrase}", "delivery")[0].id,
                    post(session, f"p2-{i}", "ashby", name, equivalent_title, place,
                         f"{body} {shared} Apply through this site.")[0].id,
                }
                negatives = {
                    post(session, f"n1-{i}", "lever", name, title, place, f"{other_role} {shared}")[0].id,
                    post(session, f"n2-{i}", "ashby", name, title, place, f"{body} {shared}", "governance")[0].id,
                    post(session, f"n3-{i}", "lever", name, f"Lead {title}", place, f"{body} {shared}")[0].id,
                    post(session, f"n4-{i}", "ashby", name, title, "Other City", f"{body} {shared}")[0].id,
                }
                groups.append((target, positives, negatives))
            session.commit()
            options = {}
            for cutoff in thresholds:
                with patch.object(module, "_REPOST_SIMILARITY", cutoff):
                    counts = []
                    for target, positives, negatives in groups:
                        found = {row["posting_id"] for row in module.possible_cross_source_reposts(session,*target)}
                        counts.append(Counter(tp=len(found & positives), fp=len(found & negatives),
                                              positive=len(positives), negative=len(negatives)))
                    options[cutoff] = counts
            return options
    finally:
        engine.dispose()


class NoVectors:
    _lock = RLock()

    def query_verified_facts(self, *args, **kwargs):
        return {}


def rag_rows(groups, module, thresholds, mode):
    engine = create_migrated_sqlite_engine()
    with TemporaryDirectory(prefix="hire-steward-round2-") as scratch:
        store = PersistentVectorStore(scratch) if mode == "default_hybrid" else NoVectors()
        try:
            with Session(engine) as session:
                for index, (claim, _, _) in enumerate(groups):
                    value = {"description": claim}
                    session.add(CandidateFact(id=f"fact-{index}", fact_type="PROJECT", value_json=value,
                                               value_hash=sha256(claim.encode()).hexdigest(),
                                               verification_state="USER_VERIFIED"))
                session.commit()
                samples = {}
                for threshold in thresholds:
                    rag = module.CandidateTruthRAG(store=store, minimum_coverage=threshold)
                    if mode == "lexical_only":
                        rag.vector_sync = store
                    rows = []
                    for index, (_, answerable, unanswerable) in enumerate(groups):
                        counts = Counter(answerable=len(answerable), unanswerable=len(unanswerable))
                        for question in answerable:
                            answer = rag.query_and_synthesize(session, question)
                            counts["hits"] += answer.status == "GROUNDED" and f"fact-{index}" in answer.fact_ids
                        for question in unanswerable:
                            result = rag.query_and_synthesize(session, question)
                            counts["abstained"] += result.status != "GROUNDED"
                        rows.append(counts)
                    samples[threshold] = rows
                if mode == "default_hybrid":
                    assert store.count() == len(groups)
                return samples
        finally:
            if mode == "default_hybrid":
                store.close()
            engine.dispose()


def total(rows):
    result = Counter()
    for row in rows:
        result.update(row)
    return result


def repost_report(c):
    return {"precision": proportion(c["tp"], c["tp"] + c["fp"]),
            "recall": proportion(c["tp"], c["positive"]), "false_positives": c["fp"],
            "negative_examples": c["negative"]}


def rag_report(c):
    return {"answerable_grounded_hit": proportion(c["hits"], c["answerable"]),
            "unanswerable_abstention": proportion(c["abstained"], c["unanswerable"])}


def repost_objective(c):
    precision = c["tp"] / max(1, c["tp"] + c["fp"])
    return 2*c["tp"] / max(1,c["tp"] + c["fp"] + c["positive"]), precision


def rag_objective(c):
    # Choose from thresholds with the best abstention, then maximize cited answers.
    return c["abstained"] / max(1,c["unanswerable"]), c["hits"] / max(1,c["answerable"])


def cross_validate(options, objective, report):
    n = len(next(iter(options.values())))
    folds = [set(range(index, n, 4)) for index in range(4)]

    def choose(indices):
        return max(options, key=lambda cutoff: (*objective(total(options[cutoff][i] for i in indices)), cutoff))

    selected = []
    held = []
    for fold in folds:
        cutoff = choose(sorted(set(range(n)) - fold))
        selected.append(cutoff)
        held.extend(options[cutoff][i] for i in sorted(fold))
    return {"selected": choose(range(n)), "fold_thresholds": selected, "dev_cross_validation": report(total(held))}


def no_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.sendto"}:
        raise RuntimeError("External networking is disabled for round-two evaluation")


def main(split, output):
    raw = DATA.read_bytes()
    dataset = json.loads(raw)[split]
    fingerprint = sha256(raw).hexdigest()
    baseline_repost = load_baseline("job_identity")
    baseline_rag = load_baseline("rag_retrieval")
    sys.addaudithook(no_network)
    thresholds = {}
    if split == "development":
        repost_grid = repost_rows(dataset["reposts"], job_identity, GRID)
        rag_grid = rag_rows(dataset["rag"], rag_retrieval, GRID, "lexical_only")
        thresholds = {"reposts": cross_validate(repost_grid, repost_objective, repost_report),
                      "rag": cross_validate(rag_grid, rag_objective, rag_report)}
    else:
        calibration = json.loads((output / "development.json").read_text())
        assert calibration["dataset_sha256"] == fingerprint
        thresholds = calibration["thresholds"]
        assert job_identity._REPOST_SIMILARITY == thresholds["reposts"]["selected"]
        assert rag_retrieval.CandidateTruthRAG().minimum_coverage == thresholds["rag"]["selected"]
        with (output / "test.started").open("x", encoding="utf-8") as sentinel:
            sentinel.write(fingerprint)
    repost_cutoff = thresholds["reposts"]["selected"]
    rag_cutoff = thresholds["rag"]["selected"]
    result = {
        "split": split, "baseline": BASELINE, "dataset_sha256": fingerprint, "thresholds": thresholds,
        "reposts": {
            "before": repost_report(total(repost_rows(dataset["reposts"], baseline_repost, (BASELINE_SCORE,))[BASELINE_SCORE])),
            "after": repost_report(total(repost_rows(dataset["reposts"], job_identity, (repost_cutoff,))[repost_cutoff])),
        },
        "rag": {
            mode: {
                "before": rag_report(total(rag_rows(dataset["rag"], baseline_rag, (BASELINE_SCORE,), mode)[BASELINE_SCORE])),
                "after": rag_report(total(rag_rows(dataset["rag"], rag_retrieval, (rag_cutoff,), mode)[rag_cutoff])),
            } for mode in ("lexical_only", "default_hybrid")
        },
    }
    (output / f"{split}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    split, directory = sys.argv[1:]
    if split not in ("development", "test"):
        raise SystemExit("Choose development or test")
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    main(split, output)
