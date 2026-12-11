import asyncio
import logging
from dataclasses import replace

import httpx
import pytest

from backend.app.adapters import lever_application_submission
from backend.app.adapters.lever_application_submission import (
    LeverApplication,
    LeverApplicationSubmissionAdapter,
    LeverSubmissionCredentials,
)


SITE = "controlled-employer"
POSTING_ID = "c948ce02-cd48-44b5-99a5-d284919a2f8b"
APPLICATION_ID = "cd93d713-0cbf-4cf6-86f4-1e6c7be34edb"
KEY = "fixture +/%?& key"


def _application() -> LeverApplication:
    return LeverApplication(site=SITE, posting_id=POSTING_ID, name="Test Candidate", email="candidate@example.test")


def _adapter(handler: httpx.MockTransport) -> LeverApplicationSubmissionAdapter:
    return LeverApplicationSubmissionAdapter(LeverSubmissionCredentials(site=SITE, api_key=KEY), transport=handler)


def test_lever_uses_fixed_posting_origin_and_documented_multipart_receipt(caplog):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "applicationId": APPLICATION_ID})

    credentials = LeverSubmissionCredentials(site=SITE, api_key=KEY)
    application = replace(_application(), resume_pdf=b"%PDF-1.7\nfixture", phone="+1 555 0100", comments="Approved")
    with caplog.at_level(logging.INFO):
        result = _adapter(httpx.MockTransport(handle)).submit(application)

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert request.url.scheme == "https"
    assert request.url.host == "api.lever.co"
    assert request.url.path == f"/v0/postings/{SITE}/{POSTING_ID}"
    assert dict(request.url.params) == {"key": KEY}
    assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
    assert b'name="name"\r\n\r\nTest Candidate' in request.content
    assert b'name="email"\r\n\r\ncandidate@example.test' in request.content
    assert b'name="phone"\r\n\r\n+1 555 0100' in request.content
    assert b'name="comments"\r\n\r\nApproved' in request.content
    assert b'name="resume"; filename="resume.pdf"\r\nContent-Type: application/pdf' in request.content
    assert application.resume_pdf in request.content
    assert KEY not in repr(credentials)
    assert "candidate@example.test" not in repr(application)
    assert "api.lever.co" not in caplog.text
    assert result.status == "confirmed"
    assert result.application_id == APPLICATION_ID
    assert result.status_code == 200


def test_lever_rejects_different_site_before_network():
    def handle(request):
        pytest.fail("The bound company credential must never be sent to another site")

    result = _adapter(httpx.MockTransport(handle)).submit(replace(_application(), site="other-employer"))

    assert (result.status, result.application_id, result.reason) == ("rejected", None, "site_mismatch")


@pytest.mark.parametrize(("field", "invalid"), [
    ("site", "attacker/../controlled-employer"),
    ("posting_id", "posting?other=123"),
    ("name", " \t"),
    ("email", "candidate@example.test\r\nTo:other@example.test"),
    ("resume_pdf", b"not a PDF"),
])
def test_lever_application_rejects_invalid_fields(field, invalid):
    with pytest.raises(ValueError):
        replace(_application(), **{field: invalid})


def test_lever_uses_documented_json_shape_without_an_attachment():
    def handle(request):
        assert request.headers["content-type"] == "application/json"
        assert request.content == b'{"name":"Test Candidate","email":"candidate@example.test"}'
        return httpx.Response(200, json={"ok": True, "applicationId": APPLICATION_ID})

    assert _adapter(httpx.MockTransport(handle)).submit(_application()).status == "confirmed"


@pytest.mark.parametrize("response", [
    httpx.Response(302, headers={"Location": "https://example.test/redirect"}),
    httpx.Response(200, text="<html>gateway</html>"),
    httpx.Response(200, json={"ok": True}),
    httpx.Response(200, json={"ok": True, "applicationId": "  "}),
    httpx.Response(200, json={"ok": 1, "applicationId": APPLICATION_ID}),
    httpx.Response(200, json={"ok": True, "applicationId": APPLICATION_ID, "error": "Contradictory receipt"}),
    httpx.Response(200, content=b'{"ok":false,"ok":true,"applicationId":"fixture-receipt"}'),
    httpx.Response(200, content=b'{"ok":true,"applicationId":"first","applicationId":"second"}'),
    httpx.Response(201, json={"ok": True, "applicationId": APPLICATION_ID}),
    httpx.Response(400, json={"ok": False, "applicationId": APPLICATION_ID, "error": "Contradictory rejection"}),
    httpx.Response(409, json={"ok": False, "error": "Maybe already applied"}),
    httpx.Response(502, json={"ok": False, "error": "gateway"}),
    httpx.Response(400, text="unexpected gateway response"),
    httpx.Response(200, json={"ok": True, "applicationId": APPLICATION_ID, "oversized": "x" * 20000}),
])
def test_lever_does_not_confirm_ambiguous_response_or_replay_request(response):
    call_count = 0

    def handle(request):
        nonlocal call_count
        call_count += 1
        return response

    result = _adapter(httpx.MockTransport(handle)).submit(_application())

    assert call_count == 1
    assert (result.status, result.application_id, result.reason) == ("uncertain", None, "provider_response_unverified")


@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 422, 429])
def test_lever_returns_only_sanitized_provider_rejection(status_code):
    result = _adapter(httpx.MockTransport(lambda request: httpx.Response(
        status_code, json={"ok": False, "error": KEY},
    ))).submit(_application())

    reason = "rate_limited" if status_code == 429 else "provider_rejected"
    assert (result.status, result.application_id, result.reason, result.status_code) == ("rejected", None, reason, status_code)
    assert KEY not in repr(result)


def test_lever_read_timeout_is_uncertain_without_retry_or_raw_error(caplog):
    call_count = 0

    def handle(request):
        nonlocal call_count
        call_count += 1
        raise httpx.ReadTimeout(str(request.url), request=request)

    with caplog.at_level(logging.INFO):
        result = _adapter(httpx.MockTransport(handle)).submit(_application())

    assert call_count == 1
    assert (result.status, result.application_id, result.reason, result.status_code) == ("uncertain", None, "transport_failed", None)
    assert KEY not in repr(result)
    assert "api.lever.co" not in caplog.text


def test_lever_reads_and_closes_streamed_provider_receipt():
    class ReceiptStream(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            yield b'{"ok":true,"applicationId":'
            yield f'"{APPLICATION_ID}"}}'.encode()

        async def aclose(self):
            self.closed = True

    stream = ReceiptStream()
    adapter = _adapter(httpx.MockTransport(lambda request: httpx.Response(200, stream=stream)))

    assert adapter.submit(_application()).application_id == APPLICATION_ID
    assert stream.closed


def test_lever_cancels_slow_receipt_at_total_deadline_without_retry(monkeypatch):
    class SlowReceiptStream(httpx.AsyncByteStream):
        closed = False
        complete = False

        async def __aiter__(self):
            for chunk in (b'{"ok":', b'true,', b'"applicationId":', b'"fixture-receipt"}'):
                await asyncio.sleep(0.015)
                yield chunk
            self.complete = True

        async def aclose(self):
            self.closed = True

    monkeypatch.setattr(lever_application_submission, "_SUBMISSION_TIMEOUT_SECONDS", 0.03)
    stream = SlowReceiptStream()
    calls = []

    def handle(request):
        calls.append(request.method)
        return httpx.Response(200, stream=stream)

    result = _adapter(httpx.MockTransport(handle)).submit(_application())

    assert (result.status, result.application_id, result.reason) == ("uncertain", None, "transport_failed")
    assert calls == ["POST"]
    assert stream.closed and not stream.complete
