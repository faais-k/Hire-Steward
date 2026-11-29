# ADR-0027 — PostgreSQL-indexed job retrieval

Accepted on 2026-11-20.

PostgreSQL narrows keyword searches for opportunities through GIN expression indexes on job snapshots and employer handles. Snapshot candidates come from the latest revision by capture time and ID, and PostgreSQL returns only that revision for each candidate. The indexes are maintained with canonical writes. Migration 0017 builds them over existing rows without changing snapshots or adding an extension. Downgrading drops the two indexes and their schema-local functions.

The initial pass uses lowercase token prefixes joined by OR, so a title term and an employer term can match the same posting. It reads title, location, team, department, and the first 50,000 characters each of the description and serialized requirements. This bounds the size of the indexed document. The existing Python BM25, dense cosine, and skill ranking then fuse scores over the filtered candidate set and prioritize literal matches. BM25 corpus statistics reflect that candidate set.

PostgreSQL keyword searches match from the start of a token. For example, searching for “retenti” can find “Retention”, while “tention” alone cannot. PostgreSQL lowercase also treats “Straße” and “STRASSE” as distinct token forms for retrieval. SQLite retains its existing literal-substring and Unicode case-folding behavior. Queries made entirely of punctuation use literal matching on both databases.
