import pytest

from backend.app.domain.candidate_evidence import infer_suggested_fact_type


@pytest.mark.parametrize(("heading", "text", "expected"), [
    ("Work Experience", "Developed a certification project for the tooling group.", "EMPLOYMENT"),
    ("Selected projects", "A portfolio project involving peer employment interviews.", "PROJECT"),
    ("Academic qualifications", "Certificate course taken during a university degree.", "EDUCATION"),
    ("Skills", "Technical toolchain for project monitoring and release support.", "SKILL"),
    (None, "The word payroll appears in a generic notice.", None),
    (None, "Holds a professional license in mechanical engineering.", "CERTIFICATION"),
])
def test_fact_type_prefers_the_document_heading_and_whole_terms(heading, text, expected):
    assert infer_suggested_fact_type(heading, text) == expected
