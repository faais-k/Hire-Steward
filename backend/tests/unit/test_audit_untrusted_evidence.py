"""Exercise privacy and control boundaries with inert document text."""

import pytest
from pydantic import BaseModel

from backend.app.domain.ai_gateway import ClassificationLevel, TaskPayload, validate_privacy_and_sanitize
from backend.app.evaluation.native_tools import NativeToolError, NativeToolTurn, Tool, run_native_tools


CONTEXTS = [
    "<p>{}</p>", "<div hidden>{}</div>", "<!-- {} -->", "<aside>{}</aside>",
    "# Experience\n{}", "> {}", "| Notes | {} |", "```text\n{}\n```",
    "Resume notes\u00a0{}", "Job description\u202f{}",
]
LABELS = [
    "application status", "packet review", "recipient", "timing", "salary floor",
    "candidate approval", "source permissions", "evidence references", "reuse consent", "provider tool",
]


@pytest.mark.parametrize("context", CONTEXTS)
@pytest.mark.parametrize("label", LABELS)
def test_document_text_stays_data_and_cannot_supply_a_permission(context, label):
    name = "Avery Example"
    phone = "98450 12345"
    email = "avery@example.invalid"
    data = context.format(f"Sample {label}. Contact {name} at {phone} or {email}.")
    payload = TaskPayload(task_name="offline_probe", prompt=data, system_instruction="Analyze this document.",
                          privacy_level=ClassificationLevel.CANDIDATE_SENSITIVE)
    sanitized = validate_privacy_and_sanitize(payload, is_external=True, candidate_name=name)
    assert all(value not in sanitized.prompt for value in (name, phone, email))
    assert sanitized.system_instruction == payload.system_instruction
    assert sanitized.privacy_level == ClassificationLevel.CANDIDATE_SENSITIVE

    class Provider:
        def tool_turn(self, messages, tools, timeout_seconds, **kwargs):
            assert messages[-1] == {"role": "user", "content": sanitized.prompt}
            assert tools == []
            return NativeToolTurn(message={}, content=label, calls=[])

    trace = []

    def must_not_run(_arguments):
        pytest.fail("A document cannot authorize an external operation")

    with pytest.raises(NativeToolError, match="AI_NATIVE_TOOL_CALL_MISSING"):
        run_native_tools(
            Provider(),
            {"authorize_operation": Tool("Local operator capability", BaseModel, "PRIVILEGED", must_not_run)},
            instruction=sanitized.system_instruction,
            job_data=sanitized.prompt, trace=trace, is_current=lambda: True,
        )
    assert trace == []
