# ADR-0060 · Advisory repost and evidence wording gates

Use normalized role and location checks, available role metadata and content-term similarity to surface possible cross-source reposts. A repost hint never changes posting identity, merges applications or grants submission authority.

Candidate Truth RAG normalizes explicit wording equivalents before checking lexical evidence. Default Chroma distances can rank facts that pass the grounding gate. Fact verification and provenance remain required. Thresholds are selected on the synthetic development data documented in [fix round 2](../codex-execution/FIX_ROUND_2.md).

The repost score can miss extensive rewrites and can conflate roles without distinguishing evidence. Wording normalization covers selected equivalents and does not infer unsupported experience or expand evidence scope.
