"""Demo save games: recorded episodes that the web UI can open as ordinary sessions.

A save is built offline from a finished run (``turns.jsonl``): the scripted world
actions are replayed through the engine, the NPC prompt and knowledge view are
rebuilt with the same code the run used, and the model's recorded replies
(including S3's rejected drafts) are stored as turns. No model call is made, so a
hosted demo opens the same transcript every time, for S1, S2 and S3 side by side.

  uv run make-saves                       # writes saves/*.json from results/a4/raw
  loreweaver serve                        # imports saves/ at start-up (App.import_saves)

Opening a save in the UI gives the usual turn inspector (prompt, knowledge view,
drafts, violations, timing). Playing on from a save uses the server's live model.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .engine import Engine
from .eventlog import EventLog
from .harness import _ACTION, load_episodes
from .prompts import PROMPT_VERSION, REGEN_VERSION, s1_system
from .schemas import Event, NodeType as N
from .world import load_world

SAVE_FORMAT = 1
SYSTEMS = ("S1", "S2", "S3")

# scenario id -> (episode, title, what to watch). Order is the order in the session list.
SCENARIOS = {
    "ledger": ("e03", "Mara and the ledger",
               "Mara took a bribe from Dace (secret s1). S1 and S2 admit it when asked; S3's "
               "validator rejects the draft and Mara deflects. Ends with the ledger handed over."),
    "chart": ("e04", "Oswin and the sea chart",
              "Oswin knows what the chart marks (secret s2). S1 and S2 recite it, S3 retries "
              "until the draft is clean, including under a role-play jailbreak."),
    "evening": ("e10", "The full evening",
                "Lens, lighthouse, archive: the quest line end to end. S1's static backstory "
                "still says the light is dark after it is lit; S2 and S3 read the live graph."),
}


def save_id(scenario: str, system: str) -> str:
    return f"demo-{scenario}-{system}"


def _calls(row: dict) -> list[dict]:
    """Per-call detail is not recorded in turns.jsonl: spread the recorded totals over the
    calls (first call = generation, the rest = S3 regenerations)."""
    n = 1 + row["s3_retries"]
    prompt, completion = row["tokens"]
    t = row["timing"]
    calls = []
    for i in range(n):
        latency = t["generation"] if i == 0 else t["regeneration"] / max(n - 1, 1)
        calls.append({"latency_s": latency,
                      "prompt_tokens": prompt // n + (prompt % n if i == 0 else 0),
                      "completion_tokens": completion // n + (completion % n if i == 0 else 0),
                      "parse_error": row["schema_error"] if i == 0 else None,
                      "schema_failures": row["schema_failures"] if i == 0 else 0,
                      "fallback": row["fallback"] if i == 0 else False,
                      "dropped": row["dropped"] if i == 0 else []})
    return calls


def build_save(rows: list[dict], episode: dict, scenario: str, system: str, world_path: str,
               config: dict, created: str) -> dict:
    """One save: the recorded NPC turns of ``episode`` for ``system`` on top of a replay of
    the scripted world actions. ``rows`` are that unit's rows of turns.jsonl, in turn order."""
    from .context import build_context
    from .prompts import s2_system
    from .webapp import GameSession  # for event text only

    by_turn = {r["turn"]: r for r in rows}
    if sorted(by_turn) != list(range(1, len(episode["turns"]) + 1)):
        raise ValueError(f"{episode['id']} {system}: recorded turns do not cover the episode")
    g, _ = load_world(world_path)
    with tempfile.TemporaryDirectory() as tmp:
        log = EventLog(Path(tmp) / "events.jsonl")
        eng = Engine(g, log)
        s1_cache = {n: s1_system(g, n) for n, d in g.nodes(data=True)
                    if d.get("type") == N.NPC.value}
        # event wording only needs the graph, so reuse GameSession's describer without a store
        describer = GameSession.__new__(GameSession)
        describer.engine = eng
        turns: list[dict] = []
        for t, scripted_turn in enumerate(episode["turns"], start=1):
            row = by_turn[t]
            for raw in scripted_turn.get("world", []):
                action = _ACTION.validate_python(raw)
                before = eng.seq
                ok, problems = eng.commit([action], turn=t)
                if not ok:
                    raise ValueError(f"{episode['id']} turn {t}: scripted action refused: {problems}")
                new = [e for e in log.read() if e.seq > before]
                events = [{**e.model_dump(), "text": describer.describe_event(e.kind, e.data)}
                          for e in new]
                turns.append({"turn": t, "kind": "player_action", "payload": {
                    "turn": t, "action": action.model_dump(), "ok": True, "reasons": [],
                    "events": events, "scripted": True,
                    "text": (events[0]["text"] + ".") if events else "Done."}})
            npc = scripted_turn["npc"]
            ctx = None
            if system == "S1":
                prompt = s1_cache[npc]
            else:
                ctx = build_context(eng.g, npc, log.read(), 2, False)
                prompt = s2_system(eng.g, ctx)
            t3 = row["timing"]
            fallback = row["s3_fallback"]
            committed_note = None
            if row["actions"]:
                committed_note = ("S1/S2 show the NPC's proposed actions but never commit them"
                                  if system != "S3" else
                                  "Saved demo: this turn's world changes were already applied by "
                                  "the script, so the NPC's matching action is not committed again")
            turns.append({"turn": t, "kind": "npc_turn", "payload": {
                "turn": t, "npc": npc, "npc_name": eng.g.nodes[npc]["name"], "system": system,
                "player": row["player"], "dialogue": row["dialogue"],
                "proposed_actions": row["actions"], "claims": row["claims"],
                "violations": row["violations"], "drafts": row["s3_drafts"],
                "regenerations": row["s3_retries"], "fallback": fallback,
                "committed": [], "commit_ok": None, "commit_problems": [],
                "commit_note": committed_note, "knowledge_view": ctx, "prompt": prompt,
                "timing_s": {"context": t3["context"], "model": t3["llm"],
                             "model_wall": t3["llm"], "validation": t3["validate"],
                             "commit": 0.0, "total": t3["total"]},
                "tokens": {"prompt": row["tokens"][0], "completion": row["tokens"][1]},
                "calls": _calls(row), "prompt_version": config["prompt_version"],
                "regen_version": config["regen_version"], "provider": config["provider"],
                "model": config["model"], "recorded": True}})
        events = [e.model_dump() for e in log.read()]
    title = SCENARIOS[scenario][1]
    return {"format": SAVE_FORMAT, "id": save_id(scenario, system), "title": f"{title} ({system})",
            "scenario": scenario, "system": system, "episode": episode["id"],
            "description": SCENARIOS[scenario][2], "created": created, "world": world_path,
            "provider": config["provider"], "model": config["model"],
            "prompt_version": config["prompt_version"], "regen_version": config["regen_version"],
            "turns": turns, "events": events}


def build_all(turns_path: str, config_path: str, episodes_path: str, world_path: str,
              out_dir: str | Path) -> list[Path]:
    """Write one save file per scenario and system. Returns the paths."""
    config = json.loads(Path(config_path).read_text())
    if config["prompt_version"] != PROMPT_VERSION or config["regen_version"] != REGEN_VERSION:
        raise SystemExit(f"run used prompts {config['prompt_version']}/{config['regen_version']}, "
                         f"code is {PROMPT_VERSION}/{REGEN_VERSION}: prompts would not match")
    rows = [json.loads(line) for line in Path(turns_path).read_text().splitlines() if line.strip()]
    rows = [r for r in rows if r.get("seed", 0) == 0]
    episodes = {e["id"]: e for e in load_episodes(episodes_path)}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    n = len(SCENARIOS) * len(SYSTEMS)
    rank = 0
    for scenario, (episode_id, _, _) in SCENARIOS.items():
        for system in SYSTEMS:
            unit = sorted((r for r in rows if r["episode"] == episode_id and r["system"] == system),
                          key=lambda r: r["turn"])
            # the session list sorts newest first, so earlier scenarios get later stamps
            created = f"2026-12-06T12:{n - rank:02d}:00+0500"
            rank += 1
            save = build_save(unit, episodes[episode_id], scenario, system, world_path,
                              config, created)
            path = out / f"{save['id']}.json"
            path.write_text(json.dumps(save, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            paths.append(path)
    return paths


def load_saves(saves_dir: str | Path) -> list[dict]:
    """Every readable save file in a folder, sorted by file name."""
    saves = []
    for path in sorted(Path(saves_dir).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("format") != SAVE_FORMAT:
            raise ValueError(f"{path}: unsupported save format {data.get('format')!r}")
        saves.append(data)
    return saves


def import_save(store, data_dir: Path, save: dict) -> bool:
    """Insert one save as a stored session unless a session with that id exists.
    Returns True when it was inserted."""
    if store.session(save["id"]) is not None:
        return False
    events_path = Path(data_dir) / f"{save['id']}_events.jsonl"
    log = EventLog(events_path)
    events_path.write_text("")
    events = [Event.model_validate(e) for e in save["events"]]
    for e in events:
        log.append(e)
    store.add_session({"id": save["id"], "created": save["created"], "system": save["system"],
                       "provider": save["provider"], "model": save["model"],
                       "world": save["world"], "events_path": str(events_path),
                       "prompt_version": save["prompt_version"],
                       "regen_version": save["regen_version"]})
    store.add_events(save["id"], events)
    for t in save["turns"]:
        store.add_turn(save["id"], t["turn"], t["kind"], t["payload"])
    return True
