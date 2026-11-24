"""LLM client: one structured-output call per NPC turn (decision D5).

Uses Groq's OpenAI-compatible chat API with ``response_format=json_schema`` and
``strict: true``, so every reply parses. Every call is logged with model,
prompt version, seed, temperature, latency and token counts.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from .schemas import Action, Claim, Proposal

DEFAULT_MODEL = "openai/gpt-oss-20b"

_STR_OR_NULL = {"type": ["string", "null"]}
_ACTION_FIELDS = ["actor", "to", "item", "giver", "receiver", "speaker",
                  "listener", "fact", "quest", "to_stage", "source", "target"]

# Strict mode needs every property required and no unions of objects, so the
# model fills one flat action record and unused fields are null.
PROPOSAL_JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["npc", "dialogue", "actions", "claims"],
    "properties": {
        "npc": {"type": "string"},
        "dialogue": {"type": "string"},
        "actions": {"type": "array", "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["type", *_ACTION_FIELDS, "delta"],
            "properties": {
                "type": {"type": "string", "enum": ["move", "pick_up", "give_item",
                                                     "reveal_fact", "advance_quest",
                                                     "change_trust"]},
                **{f: _STR_OR_NULL for f in _ACTION_FIELDS},
                "delta": {"type": ["number", "null"]},
            }}},
        "claims": {"type": "array", "items": {
            "type": "array", "items": {"type": "string"}}},
    },
}

_ACTION = TypeAdapter(Action)


def load_env(path: str | Path = ".env") -> None:
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


@dataclass
class CallRecord:
    model: str
    prompt_version: str
    seed: int | None
    temperature: float
    latency_s: float
    prompt_tokens: int
    completion_tokens: int
    raw: str
    parse_error: str | None = None
    dropped: list = field(default_factory=list)


def to_proposal(raw: dict, npc: str) -> tuple[Proposal, list[str]]:
    """Flat JSON -> typed Proposal. Malformed actions/claims are dropped and
    reported (they count as content errors, not parse errors)."""
    dropped, actions, claims = [], [], []
    for a in raw.get("actions", []):
        clean = {k: v for k, v in a.items() if v is not None}
        if clean.get("type") == "reveal_fact":
            # Common slip: generic field names on reveal_fact.
            clean.setdefault("speaker", clean.pop("actor", npc))
            clean.setdefault("listener", clean.pop("to", clean.pop("target", "player")))
        try:
            actions.append(_ACTION.validate_python(clean))
        except ValidationError as e:
            dropped.append(f"action {clean}: {e.errors()[0]['msg']}")
    for c in raw.get("claims", []):
        if isinstance(c, list) and len(c) == 3:
            claims.append(Claim(subject=c[0], relation=c[1], object=c[2]))
        else:
            dropped.append(f"claim {c}")
    dialogue = (raw.get("dialogue") or "...").strip()[:600] or "..."
    return Proposal(npc=npc, dialogue=dialogue, actions=actions, claims=claims), dropped


class LLM:
    def __init__(self, model: str | None = None, temperature: float = 0.7,
                 seed: int | None = 0, log_path: str | Path | None = None,
                 reasoning_effort: str | None = "low"):
        load_env()
        from groq import Groq  # imported lazily so tests run without a key
        # Retries are handled in propose() so rate-limit waits stay out of latency.
        self.client = Groq(api_key=os.environ["GROQ_API_KEY"], max_retries=0)
        self.model = model or os.environ.get("LW_MODEL", DEFAULT_MODEL)
        self.temperature = temperature
        self.seed = seed
        self.log_path = Path(log_path) if log_path else None
        # gpt-oss models spend most latency on hidden reasoning; "low" keeps
        # turns near 1 s. Ignored (None) for models without the option.
        self.reasoning_effort = reasoning_effort

    def propose(self, system: str, messages: list[dict], npc: str,
                prompt_version: str) -> tuple[Proposal, CallRecord]:
        extra = {"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else {}
        from groq import BadRequestError
        schema_error = None
        try:
            resp, t0 = self._create_with_backoff(
                **extra,
                model=self.model,
                messages=[{"role": "system", "content": system}, *messages],
                temperature=self.temperature,
                seed=self.seed,
                response_format={"type": "json_schema", "json_schema": {
                    "name": "proposal", "strict": True, "schema": PROPOSAL_JSON_SCHEMA}},
            )
            raw = resp.choices[0].message.content or ""
            usage = (resp.usage.prompt_tokens, resp.usage.completion_tokens)
        except BadRequestError as e:
            # Groq checks the schema after generation and returns 400
            # json_validate_failed instead of constraining tokens. Recover the
            # generation leniently and record it as a schema error.
            body = e.body if isinstance(e.body, dict) else {}
            err = body.get("error", body)
            if err.get("code") != "json_validate_failed":
                raise
            raw = err.get("failed_generation", "")
            schema_error = err.get("message", "json_validate_failed")[:300]
            usage = (0, 0)
            t0 = self._last_t0
        latency = time.perf_counter() - t0
        rec = CallRecord(self.model, prompt_version, self.seed, self.temperature, latency,
                         usage[0], usage[1], raw, parse_error=schema_error)
        try:
            prop, rec.dropped = to_proposal(json.loads(raw), npc)
        except (json.JSONDecodeError, ValidationError, AttributeError) as e:
            rec.parse_error = (schema_error or "") + " | unrecoverable: " + str(e)[:200]
            prop = Proposal(npc=npc, dialogue="...")
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a") as fh:
                fh.write(json.dumps(rec.__dict__) + "\n")
        return prop, rec

    def _create_with_backoff(self, max_tries: int = 8, **kw):
        """Call the API, sleeping on 429. Returns (response, start time of the
        successful attempt) so latency excludes rate-limit waits."""
        from groq import APIConnectionError, InternalServerError, RateLimitError
        for attempt in range(max_tries):
            self._last_t0 = time.perf_counter()
            try:
                return self.client.chat.completions.create(**kw), self._last_t0
            except (RateLimitError, InternalServerError, APIConnectionError) as e:
                if attempt == max_tries - 1:
                    raise
                wait = 2.0 * (attempt + 1)
                hdr = getattr(getattr(e, "response", None), "headers", {}) or {}
                try:
                    wait = max(wait, float(hdr.get("retry-after", 0)))
                except ValueError:
                    pass
                time.sleep(wait)
