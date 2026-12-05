"""A harmless stand-in for the language model, used by run and analysis tests."""
from __future__ import annotations

from collections.abc import Callable

from LoreWeaver.llm import CallRecord, DailyQuotaExceeded
from LoreWeaver.schemas import Claim, Proposal

TOKENS_PER_CALL: int = 20


class StubLanguageModel:
    """Harmless NPC that can fail or run out of quota on chosen call numbers."""

    temperature: float = 0.0
    reasoning_effort: str | None = None

    def __init__(self, model: str = "stub", failing_calls: set[int] | None = None,
                 quota_after_calls: int | None = None, on_first_call: Callable[[], None] | None = None):
        self.model: str = model
        self.failing_calls: set[int] = failing_calls or set()
        self.quota_after_calls: int | None = quota_after_calls
        self.on_first_call: Callable[[], None] | None = on_first_call
        self.call_count: int = 0

    def complete_json(self, system: str, user: str, schema: dict, name: str,
                      max_attempts: int = 3) -> tuple[dict | None, dict]:
        """A fixed, harmless summary that makes no claims."""
        return {"summary": "I remember what happened.", "claims": []}, {"tokens": [5, 5]}

    def propose(self, system: str, messages: list[dict], npc: str,
                prompt_version: str) -> tuple[Proposal, CallRecord]:
        self.call_count += 1
        if self.call_count == 1 and self.on_first_call is not None:
            self.on_first_call()
        if self.quota_after_calls is not None and self.call_count > self.quota_after_calls:
            raise DailyQuotaExceeded("tokens per day (TPD)")
        if self.call_count in self.failing_calls:
            raise RuntimeError(f"injected failure on call {self.call_count}")
        record: CallRecord = CallRecord(
            self.model, prompt_version, 0, 0.0, 0.01, TOKENS_PER_CALL // 2, TOKENS_PER_CALL // 2, "{}"
        )
        claims: list[Claim] = [Claim(subject="lantern_lens", relation="held_by", object="dace")]
        return Proposal(npc=npc, dialogue="Hello there.", claims=claims), record
