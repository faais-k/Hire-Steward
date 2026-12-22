# External acceptance checklist

Public job board reads form a separate opt-in check outside the default tests. Review the exact board handles and terms first. The command reads one result page per selected board and prints counts only.

```powershell
uv run --locked --no-env-file python -m scripts.verify_public_boards --confirm-public-read greenhouse/lynxanalytics lever/wealthfront ashby/outmarket
```

| Integration | Acceptance action | Record |
|---|---|---|
| Greenhouse, Lever and Ashby reads | Fetch and normalize jobs from the selected public APIs | Date, board, count and exit status |
| OpenAI, Anthropic, Gemini and Groq | Configure the provider locally and authorize one inference against a synthetic task and a reviewed cost cap | Provider, model, date, usage and accepted response |
| Gmail delivery | Configure the owner-controlled inbox and recipient. Review the exact frozen packet, apply the FR-37 and consent checks, then confirm one planned delivery. Inspect the exact received message and attachment checksums independently | Date, channel and redacted receipt proof |
| Lever delivery | Supply the exact owner-controlled sandbox employer and requisition. Verify permissions and required questions, approve the frozen packet, then verify the returned identifier in the sandbox | Date, operation and redacted sandbox proof |
| Browser submission | Use the isolated employer fixture or an owner-controlled test form. Approve the packet, run the form workflow and verify the independent receipt | Date, form contract, attempted and received counts |

If a delivery reports an unknown outcome, inspect its attempt and reconcile before another attempt. Keep provider IDs, candidate documents and credentials in local records. A Gmail draft verifies draft creation. Arrival acceptance requires an independently observed test delivery.

The owner-labeled retrieval benchmark accepts a local JSON map from evidence IDs to approved text and a CSV with `query,relevant_ids`. Use a vertical bar to separate multiple evidence IDs. An empty relevance field marks an unsupported question. Use at least 50 distinct questions and keep both input files private.

```powershell
uv run --locked --no-env-file python -m scripts.evaluate_candidate_retrieval --corpus path-to-local-corpus.json --labels path-to-labels.csv
```
