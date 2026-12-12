import pytest

from backend.app.domain.public_posting_link import PublicPostingLink, parse_public_posting_link
from backend.app.domain.published_application_contact import published_application_address


@pytest.mark.parametrize(("url", "reference"), [
    ("https://job-boards.greenhouse.io/greenhouse/jobs/321?utm_source=x", PublicPostingLink("greenhouse", "greenhouse", "321")),
    ("https://jobs.lever.co/firm/3d54c777-19f4-4c1f-a589-38d181a9d030/apply", PublicPostingLink("lever", "firm", "3d54c777-19f4-4c1f-a589-38d181a9d030")),
    ("https://jobs.ashbyhq.com/firm/3d54c777-19f4-4c1f-a589-38d181a9d030/application", PublicPostingLink("ashby", "firm", "3d54c777-19f4-4c1f-a589-38d181a9d030")),
    ("https://job-boards.greenhouse.io.evil.test/firm/jobs/321", None),
    ("https://evil.test@boards.greenhouse.io/firm/jobs/321", None),
    ("https://boards.greenhouse.io:443/firm/jobs/321", None),
    ("http://boards.greenhouse.io/firm/jobs/321", None),
    ("https://boards.greenhouse.io/firm/jobs/321/apply", None),
    ("https://boards.greenhouse.io/firm%2Fother/jobs/321", None),
    ("https://boards.greenhouse.io/firm/jobs/321\n", None),
])
def test_exact_reference_parsing(url, reference):
    assert parse_public_posting_link(url) == reference


@pytest.mark.parametrize(("description", "additional", "expected"), [
    ("Apply by email to jobs@example.test.", None, "jobs@example.test"),
    ("Send your CV to: jobs@example.test", "Apply by email to jobs@example.test.", "jobs@example.test"),
    ("Apply by email to jobs@example.test", "Please send your application to other@example.test", None),
    ("For accommodations, contact careers@example.test", None, None),
    ("Do not apply by email to jobs@example.test.", None, None),
    ("Candidates previously sent their CV to jobs@example.test", None, None),
])
def test_only_explicit_application_contact_is_extracted(description, additional, expected):
    assert published_application_address(description, additional) == expected
