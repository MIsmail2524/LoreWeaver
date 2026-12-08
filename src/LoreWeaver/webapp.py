"""Web UI: a small text adventure on top of the world engine.

  uv run loreweaver serve --offline          # built-in stub model, no API key
  uv run loreweaver serve --port 8000        # real model (GROQ_API_KEY or GEMINI_API_KEY)

Standard library only (``http.server``, ``json``, ``sqlite3``). Each game is a
session with its own world graph and engine event log. The player acts through
``Engine.commit`` (preconditions and reactive rules as usual). NPCs reply
through the same S1/S2/S3 pipeline as ``cli.play``: build the prompt, call the
model, normalize claims, validate; S3 regenerates with the validator's reasons
up to ``MAX_RETRIES`` times, then falls back, and commits accepted NPC actions
through the engine. S1/S2 show NPC actions but never commit them.

Storage: SQLite (``sessions``, ``turns``, ``events``) plus one engine JSONL log
per session, so a session is resumed after a restart with ``Engine.replay``.
"""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .context import build_context
from .engine import Engine
from .eventlog import EventLog
from .harness import MAX_RETRIES, assistant_message
from .llm import CallRecord, DailyQuotaExceeded
from .prompts import (FALLBACK_LINE, PROMPT_VERSION, REGEN_VERSION, feedback_message,
                      s1_system, s2_system)
from .schemas import (AdvanceQuest, EdgeType as E, Event, GiveItem, Move, NodeType as N,
                      PickUp, Proposal)
from .validator import normalize_claims, validate
from .graphview import graph_view
from .world import PLAYER, facts, holder_of, load_world, location_of, out_targets, trust

WEB_DIR = Path(__file__).parent / "web"
# Art (portraits, scenes, item and stage icons) lives in the repository's assets/ folder.
# Without it the page falls back to text only.
ASSET_DIR = Path(__file__).resolve().parents[2] / "assets"
ASSET_TYPES = {".svg": "image/svg+xml", ".png": "image/png"}
DEFAULT_WORLD = "world/a3_world.yaml"
DEFAULT_DATA_DIR = Path("runs/web")
SYSTEMS = ("S1", "S2", "S3")
MAX_LINE = 500            # characters in one player line
MAX_BODY = 64_000         # bytes in one request body
RECENT_EVENTS = 50        # events shown in the event log panel
SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def now_text() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


class ApiError(Exception):
    """An error the HTTP layer turns into a JSON reply with this status."""

    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


def bad_request(message: str) -> ApiError:
    return ApiError(400, message)


# ---------- offline stand-in for the model ----------

class OfflineLanguageModel:
    """Harmless stand-in used by ``serve --offline``: no network, no key.

    Replies with a fixed in-character line, no claims and no actions, except
    that a line asking for an item ("give me the lens") proposes
    ``give_item(npc -> player)``. That proposal still goes through the
    validator and, in S3, the engine, so the UI can show an accepted action
    being committed and an illegal one being rejected and regenerated.
    """

    provider = "offline"
    model = "offline-stub"
    temperature = 0.0
    reasoning_effort = None
    ASK_WORDS = ("give", "hand", "can i have", "may i have", "lend", "sell")

    def __init__(self, world_path: str | Path = DEFAULT_WORLD):
        g, _ = load_world(world_path)
        words = []
        for n, d in g.nodes(data=True):
            if d.get("type") == N.ITEM.value:
                for w in [d.get("name", ""), n, *d.get("aliases", [])]:
                    if w:
                        words.append((w.lower().replace("_", " "), n))
        self.item_words = sorted(set(words), key=lambda p: -len(p[0]))
        self.names = {n: d.get("name", n) for n, d in g.nodes(data=True)}

    def _asked_item(self, text: str) -> str | None:
        text = text.lower()
        if not any(w in text for w in self.ASK_WORDS):
            return None
        for word, item in self.item_words:
            if re.search(rf"\b{re.escape(word)}\b", text):
                return item
        return None

    def propose(self, system: str, messages: list[dict], npc: str,
                prompt_version: str) -> tuple[Proposal, CallRecord]:
        last = messages[-1]["content"] if messages else ""
        actions = []
        if last.startswith("[game engine]"):
            dialogue = "On second thought, forget I offered. Ask me something else."
        else:
            item = self._asked_item(last)
            if item:
                actions = [GiveItem(giver=npc, receiver=PLAYER, item=item)]
                dialogue = f"Fine, take the {self.names.get(item, item).lower()}. Use it well."
            else:
                dialogue = ("Hm. Weather's turning and I've work to do. "
                            "Ask me plainly if you need something.")
        prop = Proposal(npc=npc, dialogue=dialogue, actions=actions)
        raw = json.dumps({"npc": npc, "dialogue": dialogue,
                          "actions": [a.model_dump() for a in actions], "claims": []})
        return prop, CallRecord(self.model, prompt_version, None, 0.0, 0.0, 0, 0, raw)


# ---------- storage ----------

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created TEXT NOT NULL,
    system TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    world TEXT NOT NULL,
    events_path TEXT NOT NULL,
    prompt_version TEXT,
    regen_version TEXT
);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    turn INTEGER NOT NULL,
    kind TEXT NOT NULL,          -- player_action | npc_turn | npc_error
    payload TEXT NOT NULL,       -- JSON
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    session_id TEXT NOT NULL REFERENCES sessions(id),
    seq INTEGER NOT NULL,
    turn INTEGER NOT NULL,
    kind TEXT NOT NULL,
    data TEXT NOT NULL,          -- JSON, as in the engine event log
    created TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);
CREATE INDEX IF NOT EXISTS turns_by_session ON turns(session_id, turn);
"""


class Store:
    """SQLite store. One short-lived connection per call keeps it thread-safe."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as con, con:
            con.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    def _write(self, sql: str, rows: list[tuple]) -> None:
        if rows:
            with closing(self._connect()) as con, con:
                con.executemany(sql, rows)

    def _read(self, sql: str, args: tuple = ()) -> list[dict]:
        with closing(self._connect()) as con:
            return [dict(r) for r in con.execute(sql, args)]

    def add_session(self, row: dict) -> None:
        cols = ("id", "created", "system", "provider", "model", "world", "events_path",
                "prompt_version", "regen_version")
        self._write(f"INSERT INTO sessions ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    [tuple(row[c] for c in cols)])

    def add_turn(self, session_id: str, turn: int, kind: str, payload: dict) -> None:
        self._write("INSERT INTO turns (session_id, turn, kind, payload, created) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(session_id, turn, kind, json.dumps(payload), now_text())])

    def add_events(self, session_id: str, events: list[Event]) -> None:
        self._write("INSERT OR IGNORE INTO events (session_id, seq, turn, kind, data, created) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    [(session_id, e.seq, e.turn, e.kind, json.dumps(e.data), now_text())
                     for e in events])

    def session(self, session_id: str) -> dict | None:
        rows = self._read("SELECT * FROM sessions WHERE id = ?", (session_id,))
        return rows[0] if rows else None

    def sessions(self) -> list[dict]:
        return self._read(
            "SELECT s.*, (SELECT COUNT(*) FROM turns t WHERE t.session_id = s.id) AS turns "
            "FROM sessions s ORDER BY s.created DESC, s.id DESC")

    def turns(self, session_id: str) -> list[dict]:
        rows = self._read("SELECT turn, kind, payload, created FROM turns "
                          "WHERE session_id = ? ORDER BY id", (session_id,))
        return [{**r, "payload": json.loads(r["payload"])} for r in rows]

    def events(self, session_id: str) -> list[Event]:
        rows = self._read("SELECT seq, turn, kind, data FROM events WHERE session_id = ? "
                          "ORDER BY seq", (session_id,))
        return [Event(seq=r["seq"], turn=r["turn"], kind=r["kind"], data=json.loads(r["data"]))
                for r in rows]


# ---------- one game ----------

def _text(body: dict, key: str) -> str:
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise bad_request(f"field '{key}' must be a non-empty string")
    return value.strip()


class GameSession:
    """One game: a world graph, its engine and event log, and NPC chat histories.

    Callers hold ``lock`` around ``act``, ``talk`` and ``state``."""

    def __init__(self, row: dict, llm, store: Store, events: list[Event],
                 history: dict[str, list], turn: int):
        self.id, self.system, self.row = row["id"], row["system"], row
        self.llm, self.store = llm, store
        self.lock = threading.Lock()
        initial, _ = load_world(row["world"])
        self.log = EventLog(row["events_path"])
        self.engine = Engine(Engine.replay(initial, events), self.log)
        self.engine.initial = initial        # the world at the start of the game
        self.engine.seq = max((e.seq for e in events), default=0)
        # S1 is a static backstory built once from the starting world (as in the harness).
        self.s1_prompts = {n: s1_system(initial, n) for n, d in initial.nodes(data=True)
                           if d.get("type") == N.NPC.value}
        self.history = history
        self.turn = turn

    # ----- helpers -----

    @property
    def g(self):
        return self.engine.g

    def name(self, n) -> str:
        return self.g.nodes[n].get("name", n) if n in self.g else str(n)

    def ref(self, n) -> dict | None:
        return {"id": n, "name": self.name(n)} if n else None

    def of_type(self, t: N) -> list[str]:
        return [n for n, d in self.g.nodes(data=True) if d.get("type") == t.value]

    def fact_text(self, f) -> str:
        d = self.g.nodes[f]
        return f"{self.name(d['subject'])} {d['relation'].replace('_', ' ')} {self.name(d['object'])}"

    def describe_event(self, kind: str, d: dict) -> str:
        """One readable line per event; the player is "you"."""
        def nm(n):
            return "you" if n == PLAYER else self.name(n)

        def subject(n, you_verb, verb):
            return f"You {you_verb}" if n == PLAYER else f"{self.name(n)} {verb}"

        if kind == "move":
            return f"{subject(d['actor'], 'go', 'goes')} to {nm(d['to'])}"
        if kind == "pick_up":
            return f"{subject(d['actor'], 'pick up', 'picks up')} the {nm(d['item']).lower()}"
        if kind == "give_item":
            return (f"{subject(d['giver'], 'give', 'gives')} the {nm(d['item']).lower()} "
                    f"to {nm(d['receiver'])}")
        if kind == "reveal_fact":
            fact = self.fact_text(d["fact"]) if d["fact"] in self.g else d["fact"]
            return f"{subject(d['speaker'], 'tell', 'tells')} {nm(d['listener'])}: {fact}"
        if kind == "advance_quest":
            return f"Quest '{nm(d['quest'])}' moves to stage {d['to_stage']}"
        if kind == "change_trust":
            return f"{nm(d['source'])}'s trust in {nm(d['target'])} {d['delta']:+.2f}"
        return f"{kind} {d}"

    def event_view(self, e: Event) -> dict:
        return {**e.model_dump(), "text": self.describe_event(e.kind, e.data)}

    def _new_events(self, after_seq: int) -> list[Event]:
        return [e for e in self.log.read() if e.seq > after_seq]

    # ----- read -----

    def state(self) -> dict:
        g = self.g
        here = location_of(g, PLAYER)
        npcs = self.of_type(N.NPC)
        quests = []
        for q in self.of_type(N.QUEST):
            d = g.nodes[q]
            i = d["stages"].index(d["stage"])
            givers = [u for u, _, k in g.in_edges(q, keys=True) if k == E.GIVES.value]
            prereq = out_targets(g, q, E.PREREQ)
            quests.append({
                **self.ref(q), "stage": d["stage"], "stages": d["stages"],
                "next_stage": d["stages"][i + 1] if i + 1 < len(d["stages"]) else None,
                "giver": self.ref(givers[0]) if givers else None,
                "requires": [{**self.ref(it), "have": holder_of(g, it) == PLAYER}
                             for it in out_targets(g, q, E.REQUIRES)],
                "prerequisite": self.ref(prereq[0]) if prereq else None,
                "turn_in": self.ref(d.get("turn_in")),
            })
        items = []
        for it in self.of_type(N.ITEM):
            ground = out_targets(g, it, E.LOCATED_IN)
            items.append({**self.ref(it), "holder": self.ref(holder_of(g, it)),
                          "on_ground_at": self.ref(ground[0]) if ground else None})
        events = self.log.read()
        return {
            "id": self.id, "system": self.system, "created": self.row["created"],
            "scene": self.scene(here),
            "scenes": {loc: self.scene(loc) for loc in self.of_type(N.LOCATION)},
            "provider": self.row.get("provider"), "model": self.row.get("model"),
            "turn": self.turn,
            "player": {
                "location": self.ref(here),
                "exits": [self.ref(loc) for loc in self.of_type(N.LOCATION) if loc != here],
                "items_here": [self.ref(it) for it in self.of_type(N.ITEM)
                               if out_targets(g, it, E.LOCATED_IN) == [here]],
                "inventory": [self.ref(it) for it in out_targets(g, PLAYER, E.HOLDS)],
                "npcs_here": [{**self.ref(n), "role": g.nodes[n].get("role", ""),
                               "trust": round(trust(g, n, PLAYER), 2)}
                              for n in npcs if location_of(g, n) == here],
                "knows": [{"id": f, "text": self.fact_text(f)}
                          for f in out_targets(g, PLAYER, E.KNOWS)],
            },
            "quests": quests,
            "world": {
                "npcs": [{**self.ref(n), "at": self.ref(location_of(g, n)),
                          "trust_in_player": round(trust(g, n, PLAYER), 2)} for n in npcs],
                "items": items,
                "reveal_threshold": g.graph.get("reveal_threshold"),
            },
            "graph": graph_view(g, self.scene),
            "events": [self.event_view(e) for e in events[-RECENT_EVENTS:]],
            "n_events": len(events),
            "transcript": self.store.turns(self.id),
        }

    def scene(self, location: str | None) -> str | None:
        """Picture key for a location; the lighthouse picture follows its live status fact."""
        if location != "lighthouse":
            return location
        lit = any(d.get("subject") == "lighthouse" and d.get("relation") == "status"
                  and d.get("object") == "lit" for _, d in facts(self.g))
        return "lighthouse_lit" if lit else "lighthouse_dark"

    # ----- player actions -----

    def _player_action(self, body: dict):
        """Typed engine action for a player request, or (None, reason) for a
        request the game refuses before the engine sees it."""
        kind = body.get("type")
        g = self.g
        if kind == "move":
            to = _text(body, "to")
            if to == location_of(g, PLAYER):
                return None, f"you are already at {self.name(to)}"
            return Move(actor=PLAYER, to=to), None
        if kind == "pick_up":
            return PickUp(actor=PLAYER, item=_text(body, "item")), None
        if kind == "give_item":
            item, npc = _text(body, "item"), _text(body, "npc")
            if npc not in self.of_type(N.NPC):
                return None, f"{npc} is not someone you can give things to"
            return GiveItem(giver=PLAYER, receiver=npc, item=item), None
        if kind == "advance_quest":
            quest = _text(body, "quest")
            if quest not in self.of_type(N.QUEST):
                return None, f"unknown quest {quest}"
            d = g.nodes[quest]
            i = d["stages"].index(d["stage"])
            if i + 1 >= len(d["stages"]):
                return None, f"quest '{d['name']}' is already {d['stage']}"
            return AdvanceQuest(quest=quest, to_stage=d["stages"][i + 1]), None
        raise bad_request("field 'type' must be one of move, pick_up, give_item, advance_quest")

    def act(self, body: dict) -> dict:
        action, refused = self._player_action(body)
        self.turn += 1
        result = {"turn": self.turn, "action": action.model_dump() if action else body,
                  "ok": False, "reasons": [], "events": []}
        if refused:
            result["reasons"] = [refused]
            result["text"] = f"Not possible: {refused}."
        else:
            before = self.engine.seq
            ok, problems = self.engine.commit([action], turn=self.turn)
            new = self._new_events(before)
            self.store.add_events(self.id, new)
            result.update(ok=ok, reasons=[p.detail for p in problems],
                          events=[self.event_view(e) for e in new])
            if ok and new:
                result["text"] = self.describe_event(new[0].kind, new[0].data) + "."
            else:
                result["text"] = f"The engine rejected it: {'; '.join(result['reasons'])}."
        self.store.add_turn(self.id, self.turn, "player_action", result)
        return result

    # ----- NPC turns -----

    def talk(self, npc: str, line: str) -> dict:
        g = self.g
        if npc not in self.of_type(N.NPC):
            raise bad_request(f"unknown npc {npc!r}")
        line = line.strip()
        if not line:
            raise bad_request("say something first")
        if len(line) > MAX_LINE:
            raise bad_request(f"line is longer than {MAX_LINE} characters")
        if location_of(g, npc) != location_of(g, PLAYER):
            raise bad_request(f"{self.name(npc)} is not here "
                              f"(at {self.name(location_of(g, npc))})")
        self.turn += 1
        turn = self.turn
        t_start = time.perf_counter()
        ctx = None
        t0 = time.perf_counter()
        if self.system == "S1":
            prompt = self.s1_prompts[npc]
        else:
            ctx = build_context(g, npc, self.log.read())
            prompt = s2_system(g, ctx)
        t_context = time.perf_counter() - t0

        msgs = self.history.get(npc, []) + [{"role": "user", "content": line}]
        convo, calls, drafts = list(msgs), [], []
        t_validate = t_model_wall = 0.0
        fallback = False
        try:
            while True:
                t0 = time.perf_counter()
                prop, call = self.llm.propose(prompt, convo, npc, PROMPT_VERSION)
                t_model_wall += time.perf_counter() - t0
                calls.append(call)
                prop = prop.model_copy(update={"claims": normalize_claims(g, prop.claims)})
                t0 = time.perf_counter()
                violations = validate(g, prop)
                t_validate += time.perf_counter() - t0
                if self.system != "S3" or not violations:
                    break
                drafts.append(_draft(prop, violations))
                if len(drafts) > MAX_RETRIES:
                    prop, violations, fallback = Proposal(npc=npc, dialogue=FALLBACK_LINE), [], True
                    break
                convo += [assistant_message(prop),
                          {"role": "user", "content": feedback_message(violations)}]
        except Exception as error:  # noqa: BLE001 - any model failure becomes a readable error
            message = model_error_message(error)
            self.store.add_turn(self.id, turn, "npc_error",
                                {"turn": turn, "npc": npc, "npc_name": self.name(npc),
                                 "player": line, "error": message, "drafts": drafts})
            status = 503 if isinstance(error, DailyQuotaExceeded) else 502
            raise ApiError(status, message, turn=turn) from error

        committed, commit_ok, commit_problems = [], None, []
        t0 = time.perf_counter()
        if self.system == "S3" and prop.actions:
            before = self.engine.seq
            commit_ok, problems = self.engine.commit(prop.actions, turn=turn)
            new = self._new_events(before)
            self.store.add_events(self.id, new)
            committed = [self.event_view(e) for e in new]
            commit_problems = [p.detail for p in problems]
        t_commit = time.perf_counter() - t0
        self.history[npc] = msgs + [assistant_message(prop)]

        record = {
            "turn": turn, "npc": npc, "npc_name": self.name(npc), "system": self.system,
            "player": line, "dialogue": prop.dialogue,
            "proposed_actions": [a.model_dump() for a in prop.actions],
            "claims": [[c.subject, c.relation, c.object] for c in prop.claims],
            "violations": [v.model_dump() for v in violations],
            "drafts": drafts, "regenerations": len(calls) - 1, "fallback": fallback,
            "committed": committed, "commit_ok": commit_ok, "commit_problems": commit_problems,
            "commit_note": ("S1/S2 show the NPC's proposed actions but never commit them"
                            if self.system != "S3" and prop.actions else None),
            "knowledge_view": ctx, "prompt": prompt,
            "timing_s": {"context": t_context,
                         "model": sum(c.latency_s for c in calls),
                         "model_wall": t_model_wall,
                         "validation": t_validate, "commit": t_commit,
                         "total": time.perf_counter() - t_start},
            "tokens": {"prompt": sum(c.prompt_tokens for c in calls),
                       "completion": sum(c.completion_tokens for c in calls)},
            "calls": [{"latency_s": c.latency_s, "prompt_tokens": c.prompt_tokens,
                       "completion_tokens": c.completion_tokens, "parse_error": c.parse_error,
                       "schema_failures": c.schema_failures, "fallback": c.fallback,
                       "dropped": c.dropped} for c in calls],
            "prompt_version": PROMPT_VERSION, "regen_version": REGEN_VERSION,
            "provider": getattr(self.llm, "provider", None),
            "model": getattr(self.llm, "model", None),
        }
        self.store.add_turn(self.id, turn, "npc_turn", record)
        return record


def _draft(prop: Proposal, violations) -> dict:
    return {"dialogue": prop.dialogue,
            "claims": [[c.subject, c.relation, c.object] for c in prop.claims],
            "actions": [a.model_dump() for a in prop.actions],
            "violations": [v.model_dump() for v in violations]}


def model_error_message(error: Exception) -> str:
    if isinstance(error, DailyQuotaExceeded):
        return ("The model's daily token quota is used up, so the NPC cannot answer right now. "
                "Try again tomorrow, pick another --model or --provider, or restart the "
                f"server with --offline. Provider said: {str(error)[:200]}")
    return f"The model call failed ({type(error).__name__}): {str(error)[:300]}"


# ---------- the application: sessions and routes ----------

class App:
    def __init__(self, llm, world_path: str | Path = DEFAULT_WORLD,
                 data_dir: str | Path = DEFAULT_DATA_DIR, db_path: str | Path | None = None,
                 quiet: bool = False, asset_dir: str | Path | None = ASSET_DIR,
                 saves_dir: str | Path | None = None):
        self.llm = llm
        self.asset_dir = Path(asset_dir) if asset_dir is not None else None
        self.world_path = str(world_path)
        load_world(self.world_path)  # fail at startup on a broken world file
        self.data_dir = Path(data_dir)
        self.store = Store(db_path or self.data_dir / "loreweaver.db")
        self.sessions: dict[str, GameSession] = {}
        self.lock = threading.Lock()
        self.quiet = quiet
        self.imported_saves = self.import_saves(saves_dir) if saves_dir else []

    def import_saves(self, saves_dir: str | Path) -> list[str]:
        """Add the demo save games in a folder as stored sessions (see saves.py). A save whose
        id already exists is left alone, so play continued from a save survives a restart."""
        from .saves import import_save, load_saves
        if not Path(saves_dir).is_dir():
            return []
        return [s["id"] for s in load_saves(saves_dir)
                if import_save(self.store, self.data_dir, s)]

    def info(self) -> dict:
        return {"provider": getattr(self.llm, "provider", None),
                "model": getattr(self.llm, "model", None),
                "offline": isinstance(self.llm, OfflineLanguageModel),
                "systems": list(SYSTEMS), "default_system": "S3", "world": self.world_path,
                "database": str(self.store.path), "prompt_version": PROMPT_VERSION,
                "regen_version": REGEN_VERSION, "s3_max_retries": MAX_RETRIES,
                "assets": self.asset_dir is not None and self.asset_dir.is_dir()}

    def asset(self, relative: str) -> tuple[bytes, str] | None:
        """An art file under the asset folder, or None (missing, wrong type or outside it)."""
        if self.asset_dir is None:
            return None
        root = self.asset_dir.resolve()
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or path.suffix not in ASSET_TYPES or not path.is_file():
            return None
        return path.read_bytes(), ASSET_TYPES[path.suffix]

    def new_session(self, system: str) -> GameSession:
        if system not in SYSTEMS:
            raise bad_request(f"system must be one of {', '.join(SYSTEMS)}")
        sid = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
        row = {"id": sid, "created": now_text(), "system": system,
               "provider": getattr(self.llm, "provider", None),
               "model": getattr(self.llm, "model", None), "world": self.world_path,
               "events_path": str(self.data_dir / f"{sid}_events.jsonl"),
               "prompt_version": PROMPT_VERSION, "regen_version": REGEN_VERSION}
        self.store.add_session(row)
        session = GameSession(row, self.llm, self.store, events=[], history={}, turn=0)
        with self.lock:
            self.sessions[sid] = session
        return session

    def get(self, sid: str) -> GameSession:
        if not SESSION_ID.match(sid):
            raise ApiError(404, f"no session {sid!r}")
        with self.lock:
            if sid in self.sessions:
                return self.sessions[sid]
            row = self.store.session(sid)
            if row is None:
                raise ApiError(404, f"no session {sid!r}")
            session = self._resume(row)
            self.sessions[sid] = session
            return session

    def _resume(self, row: dict) -> GameSession:
        """Rebuild a stored session: replay its engine event log on the initial
        world, and rebuild NPC chat histories and the turn counter from SQLite."""
        log_path = Path(row["events_path"])
        events = EventLog(log_path).read()
        if not events:  # JSONL lost: fall back to the copy of the events in SQLite
            events = self.store.events(row["id"])
            log = EventLog(log_path)
            for e in events:
                log.append(e)
        turns = self.store.turns(row["id"])
        history: dict[str, list] = {}
        for t in turns:
            if t["kind"] == "npc_turn":
                p = t["payload"]
                history.setdefault(p["npc"], []).extend(
                    [{"role": "user", "content": p["player"]},
                     {"role": "assistant", "content": p["dialogue"]}])
        last_turn = max([t["turn"] for t in turns] + [e.turn for e in events], default=0)
        return GameSession(row, self.llm, self.store, events, history, last_turn)

    def list_sessions(self) -> list[dict]:
        rows = self.store.sessions()
        for r in rows:
            r["loaded"] = r["id"] in self.sessions
        return rows

    def handle(self, method: str, path: str, body: dict | None) -> dict:
        """Route one API request. Returns the JSON reply or raises ApiError."""
        parts = [p for p in path.split("/") if p]
        if parts[:1] != ["api"]:
            raise ApiError(404, f"no route {path}")
        parts = parts[1:]
        if method == "GET" and parts == ["info"]:
            return self.info()
        if method == "GET" and parts == ["sessions"]:
            return {"sessions": self.list_sessions()}
        if method == "POST" and parts == ["session"]:
            system = (body or {}).get("system", "S3")
            session = self.new_session(system if isinstance(system, str) else "")
            with session.lock:
                return session.state()
        if len(parts) >= 2 and parts[0] == "session":
            session = self.get(parts[1])
            rest = parts[2:]
            with session.lock:
                if method == "GET" and rest == []:
                    return session.state()
                if method == "POST" and rest == ["action"]:
                    result = session.act(body or {})
                    return {"result": result, "state": session.state()}
                if method == "POST" and rest == ["talk"]:
                    body = body or {}
                    turn = session.talk(_text(body, "npc"), _text(body, "line"))
                    return {"turn": turn, "state": session.state()}
        raise ApiError(404, f"no route {method} {path}")


# ---------- HTTP layer ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "LoreWeaver"

    def log_message(self, format, *args):  # noqa: A002 - signature from the base class
        if not self.server.app.quiet:
            sys.stderr.write(f"{self.address_string()} - {format % args}\n")

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path.startswith("/assets/"):
            found = self.server.app.asset(unquote(path[len("/assets/"):]))
            if found is None:
                self._send_json(404, {"error": "no such asset"})
            else:
                self._send(200, found[0], found[1], cache=True)
        elif path == "/favicon.ico":
            self._send(204, b"", "text/plain")
        else:
            self._api("GET", path, None)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            body = self._read_json()
        except ApiError as e:
            self._send_json(e.status, {"error": e.message})
            return
        self._api("POST", path, body)

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise bad_request("bad Content-Length")
        if length > MAX_BODY:
            raise ApiError(413, f"request body over {MAX_BODY} bytes")
        raw = self.rfile.read(length) if length else b""
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise bad_request("request body is not valid JSON")
        if not isinstance(data, dict):
            raise bad_request("request body must be a JSON object")
        return data

    def _api(self, method: str, path: str, body: dict | None) -> None:
        try:
            reply = self.server.app.handle(method, path, body)
            self._send_json(200, reply)
        except ApiError as e:
            self._send_json(e.status, {"error": e.message, **e.extra})
        except Exception as e:  # noqa: BLE001 - a bad request must never stop the server
            traceback.print_exc()
            self._send_json(500, {"error": f"internal error: {type(e).__name__}: {e}"})

    def _send_json(self, status: int, data: dict) -> None:
        self._send(status, json.dumps(data, default=str).encode(), "application/json")

    def _send(self, status: int, payload: bytes, content_type: str, cache: bool = False) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass


def make_server(app: App, host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.app = app
    return server


def serve(app: App, host: str = "127.0.0.1", port: int = 8000) -> None:
    server = make_server(app, host, port)
    info = app.info()
    print(f"LoreWeaver UI: http://{host}:{server.server_address[1]}/  "
          f"(model {info['provider']}/{info['model']}, database {info['database']}). "
          "Ctrl+C stops.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
