"""Fixed vocabulary and output contract for paid public requirement ranking."""

from __future__ import annotations

from hashlib import sha256
import os
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.app.domain.ai_gateway import ClassificationLevel, TaskPayload
from backend.app.domain.job_matching import JobRequirement, RequirementCategory

CONSENT_VERSION = "groq-public-requirements-v1"
TASK_PREFIX = "public-rank-v1:"
PROVIDER = "groq"
MODEL = "openai/gpt-oss-20b"
HostedProvider = Literal["groq", "gemini", "openai", "anthropic"]
MODELS: dict[HostedProvider, str] = {
    "groq": MODEL, "gemini": "gemini-3.6-flash", "openai": "gpt-6.1-sol", "anthropic": "claude-sonnet-5-5",
}
MULTI_PROVIDER_CONSENT_VERSION = "hosted-public-requirements-v2"
NATIVE_CONSENT_VERSION = "hosted-native-public-v1"


def consent_version(provider: HostedProvider) -> str:
    if native_runtime_enabled():
        return NATIVE_CONSENT_VERSION
    return CONSENT_VERSION if provider == PROVIDER else MULTI_PROVIDER_CONSENT_VERSION

ORIGIN = "https://api.groq.com/openai"
MAX_COMPLETION_TOKENS = 512
MAX_REQUIREMENTS = 12
SYSTEM_INSTRUCTION = (
    "Rank every supplied requirement index by importance for the advertised role. "
    "Use only these job categories and keywords. Required qualifications generally outrank preferred ones. "
    "Return one JSON object with ranked_indices, a list containing each supplied integer index once."
)
RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "public_requirement_ranking",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"ranked_indices": {"type": "array", "items": {"type": "integer"}}},
            "required": ["ranked_indices"],
            "additionalProperties": False,
        },
    },
}

SKILL_WORDS = frozenset("""
    agile airflow analytics angular api aws azure backend bash bi c c++ c# cicd cloud css
    dashboard data database dbt debugging docker documentation etl fastapi flask frontend git github
    gcp go governance graphql html java javascript jenkins kafka kotlin kubernetes linux machine
    learning llm ml mongodb monitoring mysql networking node nosql pandas pipeline postgresql
    powerbi python pytorch qa react redis rest risk ruby rust scala security shell snowflake spark
    sql statistics swift tableau tensorflow terraform testing typescript ui ux visualization vue
""".split())
ROLE_WORDS = SKILL_WORDS | frozenset("""
    analyst architect associate developer development engineer engineering fullstack intern internship
    junior lead manager platform principal research scientist senior software specialist staff
""".split())


def runtime_enabled() -> bool:
    return os.environ.get("HIRE_STEWARD_ENABLE_HOSTED_DRAFTS", "").strip().lower() == "true"


def native_runtime_enabled() -> bool:
    return runtime_enabled() and os.environ.get("HIRE_STEWARD_ENABLE_HOSTED_NATIVE_TOOLS", "").strip().lower() == "true"


def generation_mode(provider: HostedProvider) -> Literal["GROQ_PUBLIC_RANKING", "HOSTED_PUBLIC_RANKING", "HOSTED_NATIVE_PUBLIC_RANKING"]:
    if native_runtime_enabled():
        return "HOSTED_NATIVE_PUBLIC_RANKING"
    return "GROQ_PUBLIC_RANKING" if provider == PROVIDER else "HOSTED_PUBLIC_RANKING"


def _vocabulary(text: str, permitted: frozenset[str]) -> list[str]:
    words = re.findall(r"(?<![\w+\#])[a-z][a-z0-9]*(?:\+\+|#)?(?![\w+\#])", text[:4000].lower())
    return list(dict.fromkeys(word for word in words if word in permitted))[:8]


class _PublicRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    index: int
    category: Literal["required", "preferred"]
    keywords: list[str] = Field(min_length=1, max_length=8)


class _PublicRankingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    role_keywords: list[str] = Field(max_length=8)
    requirements: list[_PublicRequirement] = Field(min_length=2, max_length=MAX_REQUIREMENTS)


class _PublicRankingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    ranked_indices: list[int] = Field(min_length=2, max_length=MAX_REQUIREMENTS)


def build_public_ranking_input(
    title: str, requirements: list[JobRequirement],
) -> tuple[list[str], str] | None:
    """Project source text onto a small static vocabulary and retain local ID associations."""
    requirement_ids: list[str] = []
    items: list[_PublicRequirement] = []
    for requirement in requirements:
        if requirement.is_subjective or requirement.category not in {
            RequirementCategory.REQUIRED_QUALIFICATION, RequirementCategory.PREFERRED_QUALIFICATION,
        }:
            continue
        keywords = _vocabulary(requirement.text, SKILL_WORDS)
        if not keywords:
            continue
        category: Literal["required", "preferred"] = (
            "required" if requirement.category is RequirementCategory.REQUIRED_QUALIFICATION else "preferred"
        )
        items.append(_PublicRequirement(index=len(items), category=category, keywords=keywords))
        requirement_ids.append(requirement.id)
        if len(items) == MAX_REQUIREMENTS:
            break
    if len(items) < 2:
        return None
    model = _PublicRankingInput(role_keywords=_vocabulary(title, ROLE_WORDS), requirements=items)
    return requirement_ids, model.model_dump_json()


def ranking_scope(posting_id: str, snapshot_digest: str, prompt: str, provider: HostedProvider = "groq") -> str:
    target = sha256(f"{consent_version(provider)}:{MODELS[provider]}:{posting_id}:{snapshot_digest}".encode()).hexdigest()[:32]
    body = sha256(prompt.encode()).hexdigest()
    return f"{TASK_PREFIX}{target}:{body}"


def is_public_ranking_payload(payload: TaskPayload) -> bool:
    if (
        payload.privacy_level != ClassificationLevel.PUBLIC_JOB_DATA
        or payload.system_instruction != SYSTEM_INSTRUCTION
        or payload.candidate_id is not None
        or payload.input_data
        or payload.metadata
        or not re.fullmatch(rf"{TASK_PREFIX}[0-9a-f]{{32}}:[0-9a-f]{{64}}", payload.task_name)
        or payload.task_name.rsplit(":", 1)[1] != sha256(payload.prompt.encode()).hexdigest()
        or len(payload.prompt) > 3072
    ):
        return False
    try:
        parsed = _PublicRankingInput.model_validate_json(payload.prompt)
    except ValidationError:
        return False
    return (
        payload.prompt == parsed.model_dump_json()
        and set(parsed.role_keywords) <= ROLE_WORDS
        and all(
            item.index == index and set(item.keywords) <= SKILL_WORDS
            for index, item in enumerate(parsed.requirements)
        )
    )


def validate_ranking(selection: object, requirement_ids: list[str]) -> list[str] | None:
    try:
        indexes = _PublicRankingOutput.model_validate(selection).ranked_indices
    except ValidationError:
        return None
    if sorted(indexes) != list(range(len(requirement_ids))):
        return None
    return [requirement_ids[index] for index in indexes]
