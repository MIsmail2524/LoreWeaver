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
    schema_failures: int = 0      # failed attempts before the accepted one
    fallback: bool = False        # no usable generation; "..." was returned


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


class DailyQuotaExceeded(RuntimeError):
    """Groq per-day token/request cap reached; retrying within the run is futile."""


def _loads(raw: str) -> dict | None:
    """Parse a generation; unwrap tool-call shaped output. None if not JSON."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(data, dict) and isinstance(data.get("arguments"), dict):
        data = data["arguments"]
    return data if isinstance(data, dict) else None


class LLM:
    def __init__(self, model: str | None = None, temperature: float = 0.7,
                 seed: int | None = 0, log_path: str | Path | None = None,
                 reasoning_effort: str | None = "low"):
        load_env()
        from groq import Groq  # imported lazily so tests run without a key
        # Retries are handled in propose() so rate-limit waits stay out of latency.
        # timeout: a stalled request must fail and be retried, never hang a run.
        self.client = Groq(api_key=os.environ["GROQ_API_KEY"], max_retries=0, timeout=30.0)
        self.rate_waits: list[float] = []   # seconds slept on 429/5xx, for diagnostics
        self.model = model or os.environ.get("LW_MODEL", DEFAULT_MODEL)
        self.temperature = temperature
        self.seed = seed
        self.log_path = Path(log_path) if log_path else None
        # gpt-oss models spend most latency on hidden reasoning; "low" keeps
        # turns near 1 s. Ignored (None) for models without the option.
        self.reasoning_effort = reasoning_effort

    # Groq 400 codes that mean "the model produced something, but not the
    # schema": json_validate_failed (schema is checked after generation, not
    # enforced per token), tool_use_failed (JSON wrapped as a tool call),
    # output_parse_failed (reasoning text instead of JSON).
    SCHEMA_FAILURES = ("json_validate_failed", "tool_use_failed", "output_parse_failed")

    def propose(self, system: str, messages: list[dict], npc: str,
                prompt_version: str, max_attempts: int = 3) -> tuple[Proposal, CallRecord]:
        """One NPC proposal. On a schema failure, resample (seed + attempt) up
        to ``max_attempts`` in total; if all fail, recover what the last
        failed generation contains, else return a fallback line. Latency is
        the sum of all attempts, since retries are part of serving the turn."""
        from groq import BadRequestError
        extra = {"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else {}
        errors, latency, usage, raw = [], 0.0, (0, 0), ""
        data = None
        for attempt in range(max_attempts):
            seed = None if self.seed is None else self.seed + attempt
            try:
                resp, t0 = self._create_with_backoff(
                    **extra,
                    model=self.model,
                    messages=[{"role": "system", "content": system}, *messages],
                    temperature=self.temperature,
                    seed=seed,
                    response_format={"type": "json_schema", "json_schema": {
                        "name": "proposal", "strict": True, "schema": PROPOSAL_JSON_SCHEMA}},
                )
                latency += time.perf_counter() - t0
                raw = resp.choices[0].message.content or ""
                usage = (usage[0] + resp.usage.prompt_tokens,
                         usage[1] + resp.usage.completion_tokens)
                data = _loads(raw)
                if data is not None:
                    break
                errors.append("unparseable 200 response")
            except BadRequestError as e:
                latency += time.perf_counter() - self._last_t0
                body = e.body if isinstance(e.body, dict) else {}
                err = body.get("error", body)
                if err.get("code") not in self.SCHEMA_FAILURES:
                    raise
                errors.append(f"{err.get('code')}: {err.get('message', '')}"[:200])
                raw = err.get("failed_generation", "") or ""
        if data is None:
            data = _loads(raw)  # last resort: recover the final failed generation
        rec = CallRecord(self.model, prompt_version, self.seed, self.temperature, latency,
                         usage[0], usage[1], raw,
                         parse_error=" || ".join(errors) if errors else None)
        rec.schema_failures = len(errors)
        try:
            if data is None:
                raise ValueError("no parseable generation")
            prop, rec.dropped = to_proposal(data, npc)
        except (ValueError, ValidationError, AttributeError) as e:
            rec.parse_error = (rec.parse_error or "") + " | unrecoverable: " + str(e)[:200]
            rec.fallback = True
            prop = Proposal(npc=npc, dialogue="...")
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a") as fh:
                fh.write(json.dumps(rec.__dict__) + "\n")
        return prop, rec

    def _create_with_backoff(self, max_tries: int = 8, **kw):
        """Call the API, sleeping on 429. Returns (response, start time of the
        successful attempt) so latency excludes rate-limit waits."""
        from groq import (APIConnectionError, APITimeoutError, InternalServerError,
                          RateLimitError)
        for attempt in range(max_tries):
            self._last_t0 = time.perf_counter()
            try:
                return self.client.chat.completions.create(**kw), self._last_t0
            except (RateLimitError, InternalServerError, APIConnectionError, APITimeoutError) as e:
                msg = str(e)
                if isinstance(e, RateLimitError) and ("per day" in msg or "(TPD)" in msg
                                                      or "(RPD)" in msg):
                    raise DailyQuotaExceeded(msg[:300]) from e
                if attempt == max_tries - 1:
                    raise
                wait = 2.0 * (attempt + 1)
                hdr = getattr(getattr(e, "response", None), "headers", {}) or {}
                try:
                    wait = max(wait, float(hdr.get("retry-after", 0)))
                except ValueError:
                    pass
                wait = min(wait, 60.0)
                self.rate_waits.append(wait)
                time.sleep(wait)

    def complete_json(self, system: str, user: str, schema: dict, name: str,
                      max_attempts: int = 3) -> tuple[dict | None, dict]:
        """Generic strict-schema call with the same retry/recovery policy as
        ``propose``. Returns (data or None, info with latency/tokens/failures)."""
        from groq import BadRequestError
        extra = {"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else {}
        info = {"latency_s": 0.0, "tokens": [0, 0], "failures": []}
        raw = ""
        for attempt in range(max_attempts):
            seed = None if self.seed is None else self.seed + attempt
            try:
                resp, t0 = self._create_with_backoff(
                    **extra, model=self.model, temperature=0.0, seed=seed,
                    messages=[{"role": "system", "content": system},
                              {"role": "user", "content": user}],
                    response_format={"type": "json_schema", "json_schema": {
                        "name": name, "strict": True, "schema": schema}})
                info["latency_s"] += time.perf_counter() - t0
                info["tokens"][0] += resp.usage.prompt_tokens
                info["tokens"][1] += resp.usage.completion_tokens
                raw = resp.choices[0].message.content or ""
                data = _loads(raw)
                if data is not None:
                    return data, info
                info["failures"].append("unparseable 200 response")
            except BadRequestError as e:
                info["latency_s"] += time.perf_counter() - self._last_t0
                body = e.body if isinstance(e.body, dict) else {}
                err = body.get("error", body)
                if err.get("code") not in self.SCHEMA_FAILURES:
                    raise
                info["failures"].append(err.get("code"))
                raw = err.get("failed_generation", "") or ""
        return _loads(raw), info
