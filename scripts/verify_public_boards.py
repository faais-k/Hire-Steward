"""Opt-in public GET smoke check using the production ATS adapters."""

import argparse
from datetime import datetime, timezone
import json

import httpx

from backend.app.adapters.ashby import ASHBY_DEFAULT_BASE_URL, AshbyAdapter
from backend.app.adapters.greenhouse import GREENHOUSE_DEFAULT_BASE_URL, GreenhouseAdapter
from backend.app.adapters.lever import LEVER_DEFAULT_BASE_URL, LeverPostingsAdapter
from backend.app.domain.job_posting import JobDiscoveryError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-public-read", action="store_true")
    parser.add_argument("boards", nargs="+", metavar="PROVIDER/BOARD")
    args = parser.parse_args()
    if not args.confirm_public_read:
        parser.error("Review the selected boards and pass --confirm-public-read to perform GET requests")

    adapters = {
        "greenhouse": (GreenhouseAdapter, GREENHOUSE_DEFAULT_BASE_URL),
        "lever": (LeverPostingsAdapter, LEVER_DEFAULT_BASE_URL),
        "ashby": (AshbyAdapter, ASHBY_DEFAULT_BASE_URL),
    }
    selections = [board.partition("/") for board in dict.fromkeys(args.boards)]
    if any(provider not in adapters or not separator or not handle or "/" in handle
           for provider, separator, handle in selections):
        parser.error("Each board must be a Greenhouse, Lever or Ashby board handle")

    results = []
    with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
        for provider, _, handle in selections:
            adapter_type, base = adapters[provider]
            adapter = adapter_type(client=client, base_url=base)
            result = {"provider": provider, "board": handle}
            try:
                page = adapter.fetch_page(handle, limit=25)
                postings = [adapter.parse_posting_payload(handle, raw) for raw in page or ()]
                result.update(status="verified" if postings else "empty", normalized_postings=len(postings))
            except (JobDiscoveryError, httpx.HTTPError) as exc:
                result.update(status="error", error=getattr(exc, "code", type(exc).__name__))
            results.append(result)
    print(json.dumps({"checked_at": datetime.now(timezone.utc).isoformat(), "results": results}, indent=2))
    return int(any(item["status"] != "verified" for item in results))


if __name__ == "__main__":
    raise SystemExit(main())
