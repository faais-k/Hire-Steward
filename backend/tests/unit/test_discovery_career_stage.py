import pytest

from backend.app.api.routes.job_discovery import _career_stage


@pytest.mark.parametrize(("title", "level", "expected"), [
    ("Junior AI Engineer", None, "early"),
    ("Software Engineering Internship", None, "early"),
    ("Backend Engineer", "Entry-level", "early"),
    ("Senior AI Engineer", None, "experienced"),
    ("Junior Engineer", "Senior", "experienced"),
    ("Applied AI Engineer", None, "unspecified"),
])
def test_career_stage_is_a_search_label(title, level, expected):
    assert _career_stage(title, level) == expected
