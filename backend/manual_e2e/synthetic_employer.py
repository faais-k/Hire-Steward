"""Controlled employer for the isolated manual workspace.

The fixture has no external transport, credential or production import path.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
from threading import Thread

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.db.models import JobPosting, JobPostingSnapshot
from backend.app.domain.compensation_provenance import capture_lever_compensation
from backend.app.domain.public_job_observation import public_job_digest

BOARD = "hire-steward-controlled-demo"
POSTING = "891ca362-b45e-48a8-901e-ac52d937bed6"
NAME = "Synthetic Candidate"
EMAIL = "candidate@example.test"
SALARY = {"min": 500_000, "max": 650_000, "currency": "INR", "interval": "per-year-salary"}
JOB_URL = f"https://jobs.lever.co/{BOARD}/{POSTING}"
ORIGIN = "http://localhost"
TITLE = "AI Engineer (Synthetic employer)"
SOURCE = "Python\nSynthetic evidence for the controlled local workspace.\n"


def _board_response(request: httpx.Request) -> httpx.Response:
    if request.method != "GET" or request.url.host != "api.lever.co" or request.url.path != f"/v0/postings/{BOARD}":
        raise ValueError("Synthetic board refused an unexpected request.")
    return httpx.Response(200, json=[{
        "id": POSTING, "text": TITLE,
        "descriptionPlain": "Requirements:\n- Python\n\nResponsibilities:\n- Maintain APIs for this synthetic fixture.",
        "categories": {"location": "Remote"},
        "lists": [{"text": "Requirements", "content": "<li>Python</li>"}],
        "workplaceType": "remote", "hostedUrl": JOB_URL, "applyUrl": f"{JOB_URL}/apply", "salaryRange": SALARY,
    }])


def _seed_candidate(client: TestClient) -> None:
    headers = {"Origin": ORIGIN}
    profile = client.get("/api/v1/profile")
    profile.raise_for_status()
    if profile.json()["name"] != NAME:
        client.put("/api/v1/profile", headers=headers, json={"name": NAME, "contact_info": {"email": EMAIL}}).raise_for_status()

    documents = client.get("/api/v1/documents").raise_for_status().json()
    document = next((item for item in documents if item["display_name"] == "Synthetic Python evidence"), None)
    if document is None:
        document = client.post("/api/v1/documents", headers=headers, json={"display_name": "Synthetic Python evidence"}).raise_for_status().json()
    version = client.post(
        f"/api/v1/documents/{document['document_id']}/versions", content=SOURCE,
        headers={**headers, "Content-Type": "text/plain", "X-Original-Filename": "synthetic-python.txt"},
    ).raise_for_status().json()
    facts = client.get("/api/v1/facts").raise_for_status().json()
    fact = next((item for item in facts if item["fact_type"] == "SKILL" and item["value"] == {"name": "Python"}), None)
    if fact is None:
        fact = client.post("/api/v1/facts", headers=headers, json={"fact_type": "SKILL", "value": {"name": "Python"}}).raise_for_status().json()
    path = f"/api/v1/facts/{fact['fact_id']}"
    provenance = client.get(f"{path}/provenance").raise_for_status().json()
    if not any(item["document_version_id"] == version["document_version_id"] for item in provenance):
        client.post(f"{path}/provenance", headers=headers, json={
            "document_version_id": version["document_version_id"], "byte_start": 0, "byte_end": 6, "excerpt": "Python",
        }).raise_for_status()
    if fact["verification_state"] == "UNREVIEWED":
        client.post(f"{path}/verify", headers=headers).raise_for_status()


def seed_fixture(factory: sessionmaker[Session], data_directory: Path) -> None:
    """Seed known evidence and a single provider-shaped observation in the dedicated test DB."""
    from backend.app.main import create_app

    url = factory.kw["bind"].url
    if url.host != "127.0.0.1" or url.database != "jobpilot_test" or url.username != "hire_steward_manual":
        raise ValueError("Synthetic import refused a database outside the manual testing profile.")
    with factory() as session:
        observed_directory = session.scalar(text("SHOW data_directory"))
        if Path(observed_directory).resolve() != data_directory.resolve(strict=True):
            raise ValueError("Synthetic import refused the active PostgreSQL data directory.")
        existing = session.scalar(select(JobPosting).where(JobPosting.posting_id == POSTING))
        if existing is not None and existing.public_snapshot_observation and existing.compensation_provenance:
            os.environ["HIRE_STEWARD_BROWSER_TEST_POSTING"] = f"{POSTING}:{existing.current_raw_hash}"
            return
    headers = {"Origin": ORIGIN}
    app = create_app(session_factory=factory, enable_background_services=False)
    app.state.discovery_transport = httpx.MockTransport(_board_response)
    # The exact test board is visible only to this in-process initialization. The web server
    # starts after these keys are restored and has no discovery transport in Controlled mode.
    keys = ("LIVE_DISCOVERY_ENABLED", "HIRE_STEWARD_LIVE_DISCOVERY_BOARDS")
    previous = {key: os.environ.get(key) for key in keys}
    os.environ.update({keys[0]: "true", keys[1]: f"lever/{BOARD}"})
    try:
        with TestClient(app, base_url=ORIGIN) as client:
            subscriptions = client.get("/api/v1/sources/lever/subscriptions").raise_for_status().json()
            board = next((item for item in subscriptions if item["employer_handle"] == BOARD), None)
            if board is None:
                board = client.post("/api/v1/sources/lever/subscriptions", headers=headers, json={
                    "employer_handle": BOARD, "display_name": "Synthetic local employer",
                }).raise_for_status().json()
            client.patch("/api/v1/sources/lever", headers=headers, json={
                "is_enabled": True, "capability_status": "VERIFIED_READ_ONLY",
                "terms_reviewed_at": datetime.now(timezone.utc).isoformat(),
                "terms_review_reference": "Local synthetic fixture. No public access.",
            }).raise_for_status()
            _seed_candidate(client)
            if existing is None:
                client.post("/api/v1/sources/lever/sync", headers=headers, json={
                    "subscription_id": board["id"],
                }).raise_for_status()
        with factory.begin() as session:
            job = session.scalars(select(JobPosting).where(JobPosting.posting_id == POSTING)).one()
            snapshot = session.scalars(select(JobPostingSnapshot).where(JobPostingSnapshot.posting_id == job.id)).one()
            # Unlike real boards, this isolated controlled fixture supplies its own allowlisted
            # compensation and public-observation records. Injected HTTP never mints them.
            job.compensation_provenance = capture_lever_compensation(
                board=BOARD, posting_id=POSTING, job_url=JOB_URL, raw_hash=snapshot.source_raw_hash,
                title=snapshot.title, description=snapshot.description_plain, compensation=SALARY,
                observed_at=datetime.now(timezone.utc),
            )
            job.public_snapshot_observation = {"run_id": job.last_seen_run_id, "digest": public_job_digest(
                source="lever", board=BOARD, posting_id=POSTING, raw_hash=snapshot.source_raw_hash,
                title=snapshot.title, description=snapshot.description_plain, lists=snapshot.lists_json,
                canonical_url=JOB_URL, additional_plain=snapshot.additional_plain,
            )}
            os.environ["HIRE_STEWARD_BROWSER_TEST_POSTING"] = f"{POSTING}:{job.current_raw_hash}"
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@contextmanager
def controlled_employer(root: Path):
    store = root / "employer-receipts.sqlite"
    if store.is_symlink() or store.is_junction():
        raise ValueError("Synthetic receipt storage must be inside the manual workspace.")
    with sqlite3.connect(store) as db:
        db.execute("CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, resume_sha256 TEXT, cover_sha256 TEXT)")

    class Employer(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status: int, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; form-action 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/apply/receipts":
                with sqlite3.connect(store) as db:
                    count = db.execute("SELECT count(*) FROM receipts").fetchone()[0]
                self.reply(200, f"<h1>Synthetic employer receipts</h1><p>Accepted applications: {count}</p>")
            elif self.path == "/apply":
                self.reply(200, f"""<!doctype html><html lang="en"><title>Synthetic employer</title>
                <main data-hire-steward-form="1" data-employer="{BOARD}" data-posting="{POSTING}">
                <h1>Synthetic employer</h1><p>Use the provided test candidate only. The receiver is local.</p>
                <form action="/apply" method="post" enctype="multipart/form-data">
                <label>Full name <input name="name" required></label>
                <label>Email <input type="email" name="email" required></label>
                <label>Résumé PDF <input name="resume" type="file" required></label>
                <label>Cover letter PDF <input name="cover_letter" type="file" required></label>
                <button type="submit">Submit synthetic application</button></form></main></html>""")
            else:
                self.reply(404, "<p>Page unavailable.</p>")

        def do_POST(self) -> None:
            if self.path != "/apply" or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.reply(404, "<p>Page unavailable.</p>")
                return
            content_type = self.headers.get("Content-Type", "")
            content_length = self.headers.get("Content-Length", "")
            if not content_type.startswith("multipart/form-data;") or not content_length.isascii() or not content_length.isdecimal() or len(content_length) > 7:
                self.reply(422, "<p>Expected the reviewed multipart form.</p>")
                return
            length = int(content_length)
            if not 0 < length <= 1_000_000 or self.headers.get("Cookie") or self.headers.get("Authorization"):
                self.reply(422, "<p>Invalid synthetic form.</p>")
                return
            self.connection.settimeout(5)
            data = self.rfile.read(length)
            message = BytesParser(policy=policy.default).parsebytes(f"Content-Type: {content_type}\r\n\r\n".encode() + data)
            parts = [(part.get_param("name", header="content-disposition"), part.get_payload(decode=True)) for part in message.iter_parts()]
            fields = dict(parts)
            if (len(parts) != 4 or set(fields) != {"name", "email", "resume", "cover_letter"}
                or fields["name"] != NAME.encode() or fields["email"] != EMAIL.encode()
                or not all(isinstance(fields[key], bytes) and fields[key].startswith(b"%PDF-") for key in ("resume", "cover_letter"))):
                self.reply(422, "<p>Expected the synthetic candidate and two PDFs.</p>")
                return
            receipt = "synthetic-hire-steward-001"
            try:
                with sqlite3.connect(store) as db:
                    db.execute("INSERT INTO receipts VALUES (?, ?, ?)", (
                        receipt, sha256(fields["resume"]).hexdigest(), sha256(fields["cover_letter"]).hexdigest(),
                    ))
            except sqlite3.IntegrityError:
                self.reply(409, "<p>This synthetic posting already has a recorded application.</p>")
                return
            self.reply(201, f'<output data-browser-receipt="{receipt}" data-posting="{POSTING}">Synthetic employer accepted the application.</output>')

    with ThreadingHTTPServer(("127.0.0.1", 0), Employer) as server:
        worker = Thread(target=server.serve_forever, daemon=True, name="controlled-employer")
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/apply"
        finally:
            server.shutdown()
            worker.join(5)
