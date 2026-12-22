"""Check public ATS URL policy without resolving or contacting any destination."""

import pytest

from backend.app.domain.job_posting import InvalidPostingPayloadError, validate_reference_url, validate_safe_https_url


@pytest.mark.parametrize("host", [
    "localhost", "careers.localhost", "127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.0.1",
    "169.254.0.1", "0.0.0.0", "100.64.0.1", "224.0.0.1",
    "[::1]", "[::]", "[fd00::1]", "[fe80::1]", "[2001:db8::1]",
])
@pytest.mark.parametrize("path", ["/", "/posting/42", ":443/apply", "/posting?locale=en"])
def test_public_ats_reference_rejects_non_public_destinations(host, path):
    with pytest.raises(InvalidPostingPayloadError) as error:
        validate_safe_https_url(f"https://{host}{path}", "apply_url")
    assert error.value.code == "LOCAL_REFERENCE_URL"


@pytest.mark.parametrize("url", [
    "https://careers.example.com/jobs/42", "https://careers.example.com:443/apply",
    "https://careers.example.com/日本語",
])
def test_public_ats_reference_retains_an_https_posting_link(url):
    assert validate_safe_https_url(url, "canonical_url") == url


def test_workspace_reference_stays_restorable_without_becoming_a_public_ats_link():
    url = "https://archive.local/jobs/example"
    assert validate_reference_url(url) == url
    with pytest.raises(InvalidPostingPayloadError) as error:
        validate_safe_https_url(url, "canonical_url")
    assert error.value.code == "LOCAL_REFERENCE_URL"
