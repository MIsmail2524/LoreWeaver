"""Provider selection (Groq or Gemini) in the LLM client, tested offline with fake API clients."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest

from LoreWeaver.llm import (
    LLM,
    PROPOSAL_JSON_SCHEMA,
    DailyQuotaExceeded,
    gemini_schema,
    resolve_provider,
)
from LoreWeaver.manifest import incompatibilities
from LoreWeaver.preflight import check_api_key

GEMINI_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai/"


class FakeCompletions:
    """Records each request and answers with a fixed proposal, or raises a given error."""

    def __init__(self, error: Exception | None = None):
        self.requests: list[dict[str, Any]] = []
        self.error: Exception | None = error

    def create(self, **request: Any) -> SimpleNamespace:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        content: str = json.dumps({"npc": "mara", "dialogue": "Fair winds.", "actions": [], "claims": []})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                               usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7))


def fake_client(completions: FakeCompletions) -> SimpleNamespace:
    return SimpleNamespace(chat=SimpleNamespace(completions=completions))


@pytest.fixture
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path) -> pytest.MonkeyPatch:
    """No provider settings from the shell, and no .env file in the working directory."""
    for variable in ("LW_PROVIDER", "LW_MODEL", "GROQ_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.chdir(tmp_path)
    return monkeypatch


def test_provider_comes_from_argument_then_environment_then_default(clean_environment) -> None:
    assert resolve_provider().name == "groq"
    clean_environment.setenv("LW_PROVIDER", "Gemini")
    assert resolve_provider().name == "gemini"
    assert resolve_provider("groq").name == "groq"
    with pytest.raises(ValueError, match="unknown provider"):
        resolve_provider("openrouter")


def list_valued_types(node: Any) -> list:
    """Every ``"type"`` value in a schema that is a list rather than a single type name."""
    if isinstance(node, dict):
        found: list = [node["type"]] if isinstance(node.get("type"), list) else []
        return found + [item for value in node.values() for item in list_valued_types(value)]
    if isinstance(node, list):
        return [item for value in node for item in list_valued_types(value)]
    return []


def test_gemini_schema_writes_nullable_types_as_any_of() -> None:
    assert list_valued_types(PROPOSAL_JSON_SCHEMA)
    converted: dict = gemini_schema(PROPOSAL_JSON_SCHEMA)
    action_fields: dict = converted["properties"]["actions"]["items"]["properties"]
    assert action_fields["item"] == {"anyOf": [{"type": "string"}, {"type": "null"}]}
    assert action_fields["delta"] == {"anyOf": [{"type": "number"}, {"type": "null"}]}
    assert action_fields["type"]["enum"][0] == "move"
    assert converted["required"] == PROPOSAL_JSON_SCHEMA["required"]
    assert not list_valued_types(converted)
    # The shared schema is not modified.
    assert PROPOSAL_JSON_SCHEMA["properties"]["actions"]["items"]["properties"]["item"] == {
        "type": ["string", "null"]}


def test_gemini_client_uses_its_key_endpoint_and_default_model(clean_environment) -> None:
    clean_environment.setenv("GEMINI_API_KEY", "test-key")
    llm = LLM(provider="gemini")
    assert llm.provider == "gemini"
    assert isinstance(llm.client, openai.OpenAI)
    assert str(llm.client.base_url) == GEMINI_URL
    assert llm.model == "gemini-2.5-flash"
    clean_environment.setenv("LW_MODEL", "gemini-2.5-pro")
    assert LLM(provider="gemini").model == "gemini-2.5-pro"
    # A Groq model left in LW_MODEL is not sent to Gemini, and the reverse.
    clean_environment.setenv("LW_MODEL", "openai/gpt-oss-20b")
    assert LLM(provider="gemini").model == "gemini-2.5-flash"
    assert LLM(provider="gemini", model="gemini-2.5-flash-lite").model == "gemini-2.5-flash-lite"
    clean_environment.setenv("GROQ_API_KEY", "test-key")
    pytest.importorskip("groq")
    assert LLM().model == "openai/gpt-oss-20b"
    clean_environment.setenv("LW_MODEL", "gemini-2.5-pro")
    assert LLM().model == "openai/gpt-oss-20b"


def test_missing_key_names_the_variable(clean_environment) -> None:
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        LLM(provider="gemini")
    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        LLM()


def test_gemini_proposal_sends_the_any_of_schema(clean_environment) -> None:
    clean_environment.setenv("GEMINI_API_KEY", "test-key")
    llm = LLM(provider="gemini", seed=3)
    completions = FakeCompletions()
    llm.client = fake_client(completions)
    proposal, record = llm.propose("system prompt", [{"role": "user", "content": "hi"}], "mara", "p-test")
    assert proposal.dialogue == "Fair winds."
    assert (record.prompt_tokens, record.completion_tokens, record.model) == (11, 7, "gemini-2.5-flash")
    request: dict[str, Any] = completions.requests[0]
    sent_schema: dict = request["response_format"]["json_schema"]["schema"]
    assert sent_schema == gemini_schema(PROPOSAL_JSON_SCHEMA)
    assert request["response_format"]["json_schema"]["strict"] is True
    assert "seed" not in request  # Gemini rejects the field
    assert request["reasoning_effort"] == "low"
    assert record.seed == 3  # still logged as the run's seed label


def test_groq_proposal_keeps_the_original_schema(clean_environment) -> None:
    pytest.importorskip("groq")
    clean_environment.setenv("GROQ_API_KEY", "test-key")
    llm = LLM()
    completions = FakeCompletions()
    llm.client = fake_client(completions)
    llm.propose("system prompt", [{"role": "user", "content": "hi"}], "mara", "p-test")
    assert completions.requests[0]["response_format"]["json_schema"]["schema"] == PROPOSAL_JSON_SCHEMA
    assert completions.requests[0]["seed"] == 0


def test_gemini_daily_quota_stops_the_run(clean_environment) -> None:
    clean_environment.setenv("GEMINI_API_KEY", "test-key")
    llm = LLM(provider="gemini")
    response = httpx.Response(429, request=httpx.Request("POST", GEMINI_URL + "chat/completions"))
    error = openai.RateLimitError(
        "Quota exceeded for quota metric, quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier",
        response=response, body=None)
    llm.client = fake_client(FakeCompletions(error))
    with pytest.raises(DailyQuotaExceeded):
        llm.propose("system prompt", [{"role": "user", "content": "hi"}], "mara", "p-test")


def test_gemini_daily_quota_in_the_error_body_stops_the_run(clean_environment) -> None:
    """Gemini's 429 message is only "Error code: 429"; the quota id is in the body."""
    clean_environment.setenv("GEMINI_API_KEY", "test-key")
    llm = LLM(provider="gemini")
    response = httpx.Response(429, request=httpx.Request("POST", GEMINI_URL + "chat/completions"))
    body = [{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}]}]}}]
    error = openai.RateLimitError("Error code: 429", response=response, body=body)
    llm.client = fake_client(FakeCompletions(error))
    with pytest.raises(DailyQuotaExceeded, match="PerDay"):
        llm.propose("system prompt", [{"role": "user", "content": "hi"}], "mara", "p-test")


def test_preflight_checks_the_chosen_providers_key() -> None:
    finding = check_api_key({"LW_PROVIDER": "gemini", "GEMINI_API_KEY": "secret-value"})
    assert finding.passed and "secret-value" not in finding.detail and "gemini" in finding.detail
    assert not check_api_key({"LW_PROVIDER": "gemini", "GROQ_API_KEY": "secret-value"}).passed
    assert not check_api_key({"LW_PROVIDER": "nonsense", "GEMINI_API_KEY": "x"}).passed


def test_resume_refuses_a_different_provider() -> None:
    problems: list[str] = incompatibilities({"provider": "groq"}, {"provider": "gemini"})
    assert problems == ["provider: stored 'groq', now 'gemini'"]


def test_ollama_needs_no_key_and_uses_a_long_timeout(clean_environment) -> None:
    from LoreWeaver.llm import LLM, PROVIDERS

    assert PROVIDERS["ollama"].needs_key is False and PROVIDERS["ollama"].timeout > 100
    model: LLM = LLM(provider="ollama")
    assert model.provider == "ollama" and model.model == "qwen2.5:7b-instruct"
    assert model.reasoning_effort is None  # local models do not take the option
    assert str(model.client.base_url).startswith("http://localhost:11434")


def test_ollama_address_and_model_can_be_overridden(clean_environment) -> None:
    from LoreWeaver.llm import LLM

    clean_environment.setenv("OLLAMA_BASE_URL", "http://my-gpu-box:11434/v1")
    model: LLM = LLM(provider="ollama", model="llama3.1:8b")
    assert str(model.client.base_url).startswith("http://my-gpu-box:11434") and model.model == "llama3.1:8b"


def test_hosted_providers_still_need_their_key_and_keep_reasoning_effort(clean_environment) -> None:
    from LoreWeaver.llm import LLM

    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        LLM(provider="groq")
    clean_environment.setenv("GROQ_API_KEY", "not-a-real-key")
    assert LLM(provider="groq").reasoning_effort == "low"
