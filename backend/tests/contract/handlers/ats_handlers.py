"""Contract mock route handlers and synthetic payloads for ATS integrations."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs


def _make_greenhouse_jobs(employer_handle: str) -> list[dict[str, Any]]:
    return [
        {
            "id": 1001,
            "title": "Senior AI Systems Engineer",
            "updated_at": "2026-11-18T10:00:00Z",
            "location": {"name": "Bengaluru, Karnataka, India"},
            "departments": [{"name": "Engineering"}],
            "content": "<p>We are building autonomous agent platforms with Python and PostgreSQL.</p>",
            "absolute_url": f"https://boards.greenhouse.io/{employer_handle}/jobs/1001",
        },
        {
            "id": 1002,
            "title": "Staff Platform Architect",
            "updated_at": "2026-11-18T11:00:00Z",
            "location": {"name": "Remote - India"},
            "departments": [{"name": "Infrastructure"}],
            "content": "<p>Lead architecture for scalable backend microservices and vector storage.</p>",
            "absolute_url": f"https://boards.greenhouse.io/{employer_handle}/jobs/1002",
        },
        {
            "id": 1003,
            "title": "Lead QA Engineer",
            "updated_at": "2026-11-18T12:00:00Z",
            "location": {"name": "Bengaluru, Karnataka, India"},
            "departments": [{"name": "Quality Assurance"}],
            "content": "<p>Design adversarial test harnesses, fault injection, and contract testing suites.</p>",
            "absolute_url": f"https://boards.greenhouse.io/{employer_handle}/jobs/1003",
        },
        {
            "id": 1004,
            "title": "Senior Full-Stack Engineer",
            "updated_at": "2026-11-18T13:00:00Z",
            "location": {"name": "Bengaluru, Karnataka, India"},
            "departments": [{"name": "Product"}],
            "content": "<p>React, TypeScript, Tailwind, FastAPI, and robust asynchronous workflows.</p>",
            "absolute_url": f"https://boards.greenhouse.io/{employer_handle}/jobs/1004",
        },
        {
            "id": 1005,
            "title": "Machine Learning Engineer",
            "updated_at": "2026-11-18T14:00:00Z",
            "location": {"name": "Remote - India"},
            "departments": [{"name": "AI/ML"}],
            "content": "<p>Fine-tuning LLMs, evaluation harnesses, and deterministic guardrail engines.</p>",
            "absolute_url": f"https://boards.greenhouse.io/{employer_handle}/jobs/1005",
        },
    ]


def _make_lever_postings(employer_handle: str) -> list[dict[str, Any]]:
    postings = []
    for i in range(1, 16):
        postings.append({
            "id": f"lever_post_{i:03d}",
            "text": f"Engineering Lead {i}",
            "createdAt": 1731936000000 + (i * 3600000),
            "description": f"<p>Responsible for engineering track {i} in autonomous systems.</p>",
            "descriptionPlain": f"Responsible for engineering track {i} in autonomous systems.",
            "categories": {
                "location": "Bengaluru, India",
                "commitment": "Full-time",
                "team": "Engineering",
                "department": "Platform",
            },
            "hostedUrl": f"https://jobs.lever.co/{employer_handle}/lever_post_{i:03d}",
            "applyUrl": f"https://jobs.lever.co/{employer_handle}/lever_post_{i:03d}/apply",
        })
    return postings


def _make_ashby_jobs(employer_handle: str) -> list[dict[str, Any]]:
    return [
        {
            "id": "ashby_job_001",
            "title": "Principal AI Researcher",
            "publishedAt": "2026-11-18T09:00:00Z",
            "department": "Research",
            "team": "Intelligence",
            "location": "Bengaluru, Karnataka, India",
            "employmentType": "FullTime",
            "workplaceType": "Remote",
            "jobUrl": f"https://jobs.ashbyhq.com/{employer_handle}/ashby_job_001",
            "descriptionPlain": "Conduct cutting-edge research in autonomous multi-agent systems and safety.",
        },
        {
            "id": "ashby_job_002",
            "title": "Security & Cryptography Specialist",
            "publishedAt": "2026-11-18T10:30:00Z",
            "department": "Security",
            "team": "Platform Security",
            "location": "Bengaluru, Karnataka, India",
            "employmentType": "FullTime",
            "workplaceType": "Hybrid",
            "jobUrl": f"https://jobs.ashbyhq.com/{employer_handle}/ashby_job_002",
            "descriptionPlain": "Implement Authenticated Encrypt-then-MAC, CSRF/SSRF defenses, and key rotation.",
        },
        {
            "id": "ashby_job_003",
            "title": "Backend Systems Architect",
            "publishedAt": "2026-11-18T11:45:00Z",
            "department": "Engineering",
            "team": "Core Platform",
            "location": "Bengaluru, Karnataka, India",
            "employmentType": "FullTime",
            "workplaceType": "Remote",
            "jobUrl": f"https://jobs.ashbyhq.com/{employer_handle}/ashby_job_003",
            "descriptionPlain": "Scale PostgreSQL durable queues, lease fencing tokens, and background reapers.",
        },
    ]


def handle_ats_request(
    method: str,
    path: str,
    query: dict[str, list[str]],
    headers: dict[str, str],
    body: bytes,
    scenario: str,
    server: Any,
) -> tuple[int, dict[str, str], bytes]:
    """Dispatch ATS request according to provider URL and test scenario."""
    # 1. Check dynamic error scenarios
    if scenario == "rate_limit":
        retry_sec = server.get_retry_after(path) if hasattr(server, "get_retry_after") else 30
        resp_headers = {
            "Content-Type": "application/json",
            "Retry-After": str(retry_sec),
        }
        resp_body = json.dumps({
            "error": "Rate limit exceeded",
            "retry_after": retry_sec,
        }).encode("utf-8")
        return 429, resp_headers, resp_body

    if scenario == "anti_bot_challenge":
        resp_headers = {
            "Content-Type": "text/html; charset=utf-8",
            "cf-mitigated": "challenge",
        }
        html_payload = (
            "<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
            "<body><div class=\"cf-turnstile\">Attention Required! | Cloudflare</div>"
            "<p>Please complete security check to continue (captcha).</p></body></html>"
        )
        return 403, resp_headers, html_payload.encode("utf-8")

    if scenario == "malformed_json":
        resp_headers = {"Content-Type": "application/json"}
        return 200, resp_headers, b"NOT_VALID_JSON{{"

    if scenario == "server_error":
        resp_headers = {"Content-Type": "application/json"}
        return 500, resp_headers, json.dumps({"error": "Internal Server Error"}).encode("utf-8")

    # 2. Greenhouse Routing
    # Normalized path strip prefix if present:
    gh_path = path
    if gh_path.startswith("/greenhouse"):
        gh_path = gh_path[len("/greenhouse"):]

    if "/v1/boards" in gh_path:
        parts = gh_path.strip("/").split("/")
        # Path: v1/boards/{handle}/jobs[/{job_id}]
        handle = parts[2] if len(parts) > 2 else "demo_company"

        if method == "POST":
            # Application submission
            job_id = parts[4] if len(parts) > 4 else "1001"
            resp_headers = {"Content-Type": "application/json"}
            resp_data = {
                "id": f"gh_app_{job_id}_999",
                "status": "submitted",
                "confirmation": "Application received successfully.",
            }
            return 200, resp_headers, json.dumps(resp_data).encode("utf-8")

        if len(parts) >= 5 and parts[3] == "jobs":
            # Job detail: v1/boards/{handle}/jobs/{job_id}
            job_id_str = parts[4]
            jobs = _make_greenhouse_jobs(handle)
            matching = [j for j in jobs if str(j["id"]) == job_id_str]
            if matching:
                return 200, {"Content-Type": "application/json"}, json.dumps(matching[0]).encode("utf-8")
            return 404, {"Content-Type": "application/json"}, json.dumps({"error": "Job not found"}).encode("utf-8")

        if len(parts) >= 4 and parts[3] == "jobs":
            # Job listing: v1/boards/{handle}/jobs
            jobs = _make_greenhouse_jobs(handle)
            return 200, {"Content-Type": "application/json"}, json.dumps({"jobs": jobs}).encode("utf-8")

    # 3. Lever Routing
    lever_path = path
    if lever_path.startswith("/lever"):
        lever_path = lever_path[len("/lever"):]

    if "/v0/postings" in lever_path:
        parts = lever_path.strip("/").split("/")
        # Path: v0/postings/{handle}[/{id}]
        handle = parts[2] if len(parts) > 2 else "demo_company"

        if method == "POST":
            # Application submission
            posting_id = parts[3] if len(parts) > 3 else "lever_post_001"
            resp_headers = {"Content-Type": "application/json"}
            resp_data = {
                "data": {
                    "id": f"lever_app_{posting_id}_888",
                    "createdAt": 1731936000000,
                }
            }
            return 200, resp_headers, json.dumps(resp_data).encode("utf-8")

        if scenario == "pagination_cycle":
            # Infinite loop trigger: return same posting id on every page
            cycle_postings = [{
                "id": "lever_post_static_cycle",
                "text": "Stuck in Cycle",
                "createdAt": 1731936000000,
                "description": "Infinite pagination loop",
                "descriptionPlain": "Infinite pagination loop",
                "categories": {"location": "Loop City", "commitment": "Full-time"},
                "hostedUrl": "https://jobs.lever.co/cycle/1",
                "applyUrl": "https://jobs.lever.co/cycle/1/apply",
            }]
            return 200, {"Content-Type": "application/json"}, json.dumps(cycle_postings).encode("utf-8")

        all_postings = _make_lever_postings(handle)
        skip = int(query.get("skip", ["0"])[0]) if "skip" in query else 0
        limit = int(query.get("limit", ["100"])[0]) if "limit" in query else 100

        if skip >= len(all_postings):
            sliced: list[dict[str, Any]] = []
        else:
            sliced = all_postings[skip : skip + limit]

        return 200, {"Content-Type": "application/json"}, json.dumps(sliced).encode("utf-8")

    # 4. Ashby Routing
    ashby_path = path
    if ashby_path.startswith("/ashby"):
        ashby_path = ashby_path[len("/ashby"):]

    if "/posting-api/job-board" in ashby_path:
        parts = ashby_path.strip("/").split("/")
        # Path: posting-api/job-board/{handle}
        handle = parts[2] if len(parts) > 2 else "demo_company"

        if method == "POST" or (len(parts) >= 4 and parts[3] == "application"):
            resp_headers = {"Content-Type": "application/json"}
            resp_data = {
                "success": True,
                "applicationId": "ashby_app_11111",
            }
            return 200, resp_headers, json.dumps(resp_data).encode("utf-8")

        if len(parts) >= 5 and parts[3] == "job":
            job_id = parts[4]
            jobs = _make_ashby_jobs(handle)
            matching = [j for j in jobs if j["id"] == job_id]
            if matching:
                return 200, {"Content-Type": "application/json"}, json.dumps(matching[0]).encode("utf-8")
            return 404, {"Content-Type": "application/json"}, json.dumps({"error": "Job not found"}).encode("utf-8")

        jobs = _make_ashby_jobs(handle)
        return 200, {"Content-Type": "application/json"}, json.dumps({"jobs": jobs}).encode("utf-8")

    # Default fallback
    return 404, {"Content-Type": "application/json"}, json.dumps({"error": f"Unknown ATS path: {path}"}).encode("utf-8")
