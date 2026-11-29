# ADR-0030 — Local Chroma index

Accepted 2026-11-21. Implements the approved FR-29 requirement and supersedes the move to pgvector proposed in the initial retrieval specification.

PostgreSQL owns facts, evidence coordinates, job postings and their snapshots. Chroma 1.5.9 stores derived vectors in private local application storage. Fact and job collections use separate directories. A fact's canonical ID keys its vector. A posting's canonical ID keys the latest job vector and the snapshot ID identifies its revision. Metadata includes the embedding model, dimension, normalization flag and source content hash.

The application passes its existing deterministic embeddings to the pinned local Rust client. Collection creation disables the built-in embedding function and telemetry. A deployment uses one FastAPI process per vector root. The process serializes index writes and reconcile-and-query operations. A change updates only affected cached records, and a full rebuild removes records missing from PostgreSQL. A failed Chroma read uses canonical lexical or keyword matching where available. Recovery switches a private marker to a fresh generation and rebuilds it. Windows can hold native index handles open after a Chroma error, so the damaged generation stays untouched. The previous SQLite vector file also stays in place for operator-controlled retention.

Candidate answers come from current verified PostgreSQL facts and their original provenance records. The system checks the cited IDs and content hashes against PostgreSQL before presenting verified claims. Job search keeps the indexed PostgreSQL lexical candidate filter and asks Chroma to rank those job IDs within that set. Job embeddings cover the first 16,000 characters of the canonical search text while lexical ranking can use the complete description.

Rebuild both collections through **AI & Usage → Local search index** or the existing same-origin rebuild route. This publishes only derived state and leaves PostgreSQL and evidence files untouched.
