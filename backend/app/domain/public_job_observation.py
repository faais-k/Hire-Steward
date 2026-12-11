"""Bind hosted drafting to the contents observed by the public ATS transport."""

from hashlib import sha256
import json


def public_job_digest(
    *, source: str, board: str, posting_id: str, raw_hash: str, title: str,
    description: str, lists: object, canonical_url: str | None, additional_plain: str | None = None,
) -> str:
    data = [source, board, posting_id, raw_hash, title, description, lists, canonical_url, additional_plain]
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
