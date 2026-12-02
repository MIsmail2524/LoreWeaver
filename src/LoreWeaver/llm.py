"""LLM client: one structured-output call per NPC turn (decision D5).

Uses an OpenAI-compatible chat API with ``response_format=json_schema`` and
``strict: true``, so every reply parses. Two providers are supported: Groq
(default, ``GROQ_API_KEY``) and Google Gemini through its OpenAI-compatible
endpoint (``GEMINI_API_KEY``). Pick one with ``LW_PROVIDER`` or ``--provider``;
one run must use one provider and one model. Every call is logged with model,
prompt version, seed, temperature, latency and token counts.
"""
from __future__ import annotations

import copy
import importlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from .schemas import Action, Claim, Proposal

DEFAULT_MODEL = "openai/gpt-oss-20b"


@dataclass(frozen=True)
class Provider:
    """An OpenAI-compatible chat API: where it lives and which key it needs."""
    name: str
    key_variable: str
    default_model: str
    sdk: str                      # Python package whose client and error classes are used
    base_url: str | None = None   # None: the SDK's own default
    sends_seed: bool = True       # Gemini's endpoint rejects "seed" (400 "Unknown name")
    model_prefixes: tuple[str, ...] = ()  # model ids this provider serves; empty: any
    needs_key: bool = True        # a local server needs no key
    timeout: float = 30.0         # seconds per request; local models on a CPU are slow
    sends_reasoning_effort: bool = True   # only some models take this option
    base_url_variable: str | None = None  # environment variable that overrides base_url

    def serves(self, model: str) -> bool:
        """Whether a model id belongs to this provider (used to ignore another provider's LW_MODEL)."""
        if self.model_prefixes:
            return model.startswith(self.model_prefixes)
        return not any(model.startswith(other.model_prefixes)
                       for other in PROVIDERS.values() if other.model_prefixes)


PROVIDERS: dict[str, Provider] = {
    "groq": Provider("groq", "GROQ_API_KEY", DEFAULT_MODEL, "groq"),
    "gemini": Provider("gemini", "GEMINI_API_KEY", "gemini-2.5-flash", "openai",
                       "https://generativelanguage.googleapis.com/v1beta/openai/",
                       sends_seed=False, model_prefixes=("gemini", "gemma")),
}
PROVIDERS["ollama"] = Provider(
    "ollama", "OLLAMA_API_KEY", "qwen2.5:7b-instruct", "openai", "http://localhost:11434/v1",
    needs_key=False, timeout=300.0, sends_reasoning_effort=False, base_url_variable="OLLAMA_BASE_URL")
DEFAULT_PROVIDER = "groq"


def resolve_provider(name: str | None = None) -> Provider:
    """The provider named here, else in ``LW_PROVIDER``, else Groq."""
    chosen = (name or os.environ.get("LW_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if chosen not in PROVIDERS:
        raise ValueError(f"unknown provider {chosen!r}; choose one of {sorted(PROVIDERS)}")
    return PROVIDERS[chosen]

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


def gemini_schema(schema: dict) -> dict:
    """Copy of a JSON schema with ``"type": [X, "null"]`` written as ``anyOf``.

    Gemini's OpenAI-compatible endpoint accepts nullable fields in the ``anyOf``
    form (what Pydantic emits) more reliably than as a list of types. The
    meaning of the schema is unchanged.
    """
    def convert(node):
        if isinstance(node, dict):
            node = {key: convert(value) for key, value in node.items()}
            types = node.get("type")
            if isinstance(types, list):
                node.pop("type")
                node["anyOf"] = [{"type": kind} for kind in types]
            return node
        if isinstance(node, list):
            return [convert(item) for item in node]
        return node
    return convert(copy.deepcopy(schema))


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
    """Per-day token/request cap reached; retrying within the run is futile."""


# Markers of a per-day limit in a 429 message: Groq says "per day", "(TPD)" or
# "(RPD)"; Gemini names quota ids such as "GenerateRequestsPerDayPerProjectPerModel".
DAILY_LIMIT_MARKERS = ("per day", "(TPD)", "(RPD)", "PerDay")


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
                 reasoning_effort: str | None = "low", provider: str | None = None):
        load_env()
        spec = resolve_provider(provider)
        key = os.environ.get(spec.key_variable) or ("local" if not spec.needs_key else None)
        if not key:
            raise RuntimeError(f"{spec.key_variable} is missing; put it in .env "
                               f"(provider {spec.name})")
        # The SDK is imported lazily so tests run without it or a key. Its error
        # classes (BadRequestError, RateLimitError, ...) have the same names in
        # the groq and openai packages.
        self.errors = importlib.import_module(spec.sdk)
        client_class = self.errors.Groq if spec.sdk == "groq" else self.errors.OpenAI
        base_url = (os.environ.get(spec.base_url_variable or "") or spec.base_url)
        options = {"base_url": base_url} if base_url else {}
        # Retries are handled in propose() so rate-limit waits stay out of latency.
        # timeout: a stalled request must fail and be retried, never hang a run.
        self.client = client_class(api_key=key, max_retries=0, timeout=spec.timeout, **options)
        self.provider = spec.name
        self.rate_waits: list[float] = []   # seconds slept on 429/5xx, for diagnostics
        # LW_MODEL is ignored when it names another provider's model (for example
        # a Groq model left in .env while LW_PROVIDER=gemini); --model always wins.
        configured = os.environ.get("LW_MODEL", "").strip()
        self.model = model or (configured if configured and spec.serves(configured)
                               else spec.default_model)
        # Without seed support, "seed" only labels repeated runs; sampling is not seeded.
        self.sends_seed = spec.sends_seed
        self.temperature = temperature
        self.seed = seed
        self.log_path = Path(log_path) if log_path else None
        # gpt-oss models spend most latency on hidden reasoning; "low" keeps
        # turns near 1 s. Gemini maps it to a small thinking budget. None
        # leaves the option out, for models without it.
        self.reasoning_effort = reasoning_effort if spec.sends_reasoning_effort else None

    def seed_option(self, seed: int | None) -> dict:
        """The seed request field, or nothing for providers that reject it."""
        return {"seed": seed} if getattr(self, "sends_seed", True) else {}

    def response_format(self, name: str, schema: dict) -> dict:
        """Strict JSON-schema response format in the form this provider accepts."""
        if self.provider == "gemini":
            schema = gemini_schema(schema)
        return {"type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema}}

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
        BadRequestError = self.errors.BadRequestError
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
                    **self.seed_option(seed),
                    response_format=self.response_format("proposal", PROPOSAL_JSON_SCHEMA),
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
        RateLimitError = self.errors.RateLimitError
        transient = (RateLimitError, self.errors.InternalServerError,
                     self.errors.APIConnectionError, self.errors.APITimeoutError)
        for attempt in range(max_tries):
            self._last_t0 = time.perf_counter()
            try:
                return self.client.chat.completions.create(**kw), self._last_t0
            except transient as e:
                # Gemini puts the quota id only in the body; str(e) is "Error code: 429".
                body = getattr(e, "body", None)
                msg = str(e) if body is None else f"{e} {json.dumps(body)}"
                if isinstance(e, RateLimitError) and any(m in msg for m in DAILY_LIMIT_MARKERS):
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
        BadRequestError = self.errors.BadRequestError
        extra = {"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else {}
        info = {"latency_s": 0.0, "tokens": [0, 0], "failures": []}
        raw = ""
        for attempt in range(max_attempts):
            seed = None if self.seed is None else self.seed + attempt
            try:
                resp, t0 = self._create_with_backoff(
                    **extra, **self.seed_option(seed), model=self.model, temperature=0.0,
                    messages=[{"role": "system", "content": system},
                              {"role": "user", "content": user}],
                    response_format=self.response_format(name, schema))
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
