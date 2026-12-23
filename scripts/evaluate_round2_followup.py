"""Measure the frozen Round 2 gates on a newly authored split. No network."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from backend.app.services import job_identity, rag_retrieval
from scripts import evaluate_fix_round2 as evaluation

# Authored after the Round 2 thresholds were frozen. No shared employers,
# descriptions, or evaluated pairs with the original Round 2 splits.
ROLES = (
    ("Senior Fulfilment Engineer", "Sr Fulfilment Developer", "Bristol, UK", "Bristol, United Kingdom",
     "Build warehouse picking routes, bin lookup caches and stock reservation transactions.",
     "Plan paths for stockroom staff, cache shelf addresses and allocate inventory atomically."),
    ("Acoustic Monitoring Engineer", "Monitoring Acoustic Developer", "Lille, France", "Lille, FR",
     "Maintain hydrophone noise calibration, ship engine classification and signal threshold alerts.",
     "Tune underwater microphones, identify vessel motors by sound and notify on excessive readings."),
    ("Parcel Scheduling Engineer", "Scheduling Parcel Developer", "Brno, Czechia", "Brno, Czech Republic",
     "Build courier shift assignments, parcel time windows and loading bay capacity predictions.",
     "Allocate delivery drivers, estimate loading dock headroom and schedule package arrival slots."),
    ("Museum Lendings Engineer", "Lendings Museum Developer", "Rome, Italy", "Roma, Italia",
     "Maintain exhibit loan approvals, crate dimensions and international customs reporting.",
     "Authorize temporary object transfers, record container sizes and prepare border paperwork."),
    ("Radio Coverage Engineer", "Coverage Radio Developer", "Bern, Switzerland", "Berne, CH",
     "Build repeater coverage maps, antenna interference alerts and handheld channel planning.",
     "Draw signal range maps, flag overlapping transmitters and plan frequency allocation for portable radios."),
    ("Recycling Sensor Engineer", "Sensor Recycling Developer", "Lisbon, Portugal", "Lisboa, PT",
     "Maintain sorter load cells and optical grade calibration for reusable container streams.",
     "Tune weight sensors and vision classifiers for discarded bottles moving through sorting belts."),
    ("Festival Check-in Engineer", "Check-in Festival Developer", "Uppsala, Sweden", "Uppsala, SE",
     "Develop entrance barcode validation, volunteer shift coverage, and band inventory tracking.",
     "Verify admission vouchers, schedule helpers and track supplies of attendee wristbands."),
    ("Hydrology Forecast Engineer", "Forecast Hydrology Developer", "Graz, Austria", "Graz, AT",
     "Build stream height ingestion, rainfall station validation, and river flood threshold reporting.",
     "Collect water levels, verify rain gauge readings, and publish alerts for overflowing waterways."),
)
BOILERPLATE = (
    "Collaborate with programme managers on outcomes and communicate status in weekly planning meetings. "
    "Write clear project notes, maintain internal documentation, share learnings across teams, "
    "support training and onboarding, and contribute to an inclusive workplace."
)

VERBS = (
    "What have you designed?", "What have you built?", "Which initiatives have you led?",
    "What have you used?", "Where have you worked?", "Which pipelines did you design?",
    "Which pipelines did you build?", "What production pipelines did you lead?",
    "What pipelines have you used?", "Which pipelines have you worked on?",
    "Which automated deployments did you build for runway lighting?",
    "What pipelines did you design for ice-sheet radar?",
)
TEST_VERBS = (
    "Which systems have you designed?", "What did you build from scratch?", "Which teams have you led?",
    "What have you previously used?", "What operations have you worked on?",
    "Which pipelines did you design for observatories?", "Which pipelines have you built?",
    "Which pipelines have you led in production?", "What pipelines did you use for ferry payments?",
    "Which pipelines did you work on?", "What pipeline components have you designed and built?",
    "Which pipelines did you lead for civil engineering inspections?",
)


def repost_ablation():
    # Paired decisions at the frozen production threshold. Preselection and
    # top-five ranking are intentionally outside this signal-level ablation.
    stages = ("description", "plus_title", "plus_location", "plus_company", "plus_role_metadata")
    results = {stage: Counter() for stage in stages}
    by_kind = {}
    for title, equivalent, city, city_alias, text, rewrite in ROLES:
        cases = (
            ("title synonym or reordered title", equivalent, city, text, True, True, True),
            ("location alias", title, city_alias, text, True, True, True),
            ("low-overlap rewrite", title, city, rewrite, True, True, True),
            ("high-overlap sibling role without metadata", title, city,
             text.replace("and", "or") + " Audit.", True, True, False),
            ("shared template and different role metadata", title, city, text, True, False, False),
            ("similar title different role", f"Lead {title}", city, text, True, True, False),
            ("different office", title, "Another Office", text, True, True, False),
            ("different employer", title, city, text, False, True, False),
        )
        for kind, other_title, place, other_text, same_company, same_role, positive in cases:
            reference = job_identity._repost_terms(f"{text} {BOILERPLATE}")
            candidate = job_identity._repost_terms(f"{other_text} {BOILERPLATE}")
            score = job_identity._repost_similarity(reference, candidate)
            accepted = score >= job_identity._REPOST_SIMILARITY
            masks = (True, job_identity._repost_title(title) == job_identity._repost_title(other_title),
                     job_identity._normalized_words(city) == job_identity._normalized_words(place),
                     same_company, same_role)
            for stage, mask in zip(stages, masks, strict=True):
                accepted = accepted and mask
                results[stage].update(positive=int(positive), negative=int(not positive),
                                      tp=int(accepted and positive), fp=int(accepted and not positive))
            counts = by_kind.setdefault(kind, Counter())
            counts.update(pairs=1, passes_description=int(score >= job_identity._REPOST_SIMILARITY),
                          advisory_hints=int(accepted), true_reposts=int(positive))
    return {stage: evaluation.repost_report(count) for stage, count in results.items()}, by_kind


def evaluate_generic_questions():
    datasets = json.loads(evaluation.DATA.read_bytes())
    baseline = evaluation.load_baseline("rag_retrieval")
    results = {}
    for split, questions in (("development", VERBS), ("test", TEST_VERBS)):
        rows = [[fact, [], list(questions[i::8])] for i, (fact, _, _) in enumerate(datasets[split]["rag"])]
        results[split] = {}
        for mode in ("lexical_only", "default_hybrid"):
            round2 = evaluation.rag_rows(rows, rag_retrieval, (.75, .80), mode)
            before = evaluation.rag_rows(rows, baseline, (.80,), mode)
            results[split][mode] = {
                label: evaluation.rag_report(evaluation.total(samples))["unanswerable_abstention"]
                for label, samples in (("baseline", before[.80]), ("round2_gate_080", round2[.80]),
                                       ("round2_gate_075", round2[.75]))
            }
    return results


def corpus_digest():
    data = (ROLES, BOILERPLATE, VERBS, TEST_VERBS, json.loads(evaluation.DATA.read_text(encoding="utf-8")))
    return sha256(json.dumps(data, sort_keys=True).encode("utf-8"))


def main(output):
    assert job_identity._REPOST_SIMILARITY == .95
    assert rag_retrieval.CandidateTruthRAG().minimum_coverage == .75
    digest = corpus_digest()
    output.mkdir(parents=True, exist_ok=True)
    with (output / "evaluation.started").open("x", encoding="utf-8") as marker:
        marker.write(digest.hexdigest())
    sys.addaudithook(evaluation.no_network)
    signals, categories = repost_ablation()
    result = {"sha256": digest.hexdigest(), "repost_ablation": signals, "repost_categories": categories,
              "generic_verb_abstention": evaluate_generic_questions()}
    (output / "aggregate.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
