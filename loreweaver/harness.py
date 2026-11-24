"""Episode runner. P2 implements S1; S2/S3 plug in through ``system_prompt``.

Per turn: apply the scripted world actions (the oracle), check the ground-truth
assertions, build the prompt, call the model, validate the proposal, score the
probe. NPC-proposed actions are scored but not committed, so the world follows
the script and ground truth stays fixed across systems (decision B7).
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import yaml
from pydantic import TypeAdapter

from .context import build_context
from .engine import Engine, check_action
from .eventlog import EventLog
from .llm import DailyQuotaExceeded
from .metrics import score_probe, summarize
from .prompts import (FALLBACK_LINE, PROMPT_VERSION, REGEN_VERSION, feedback_message,
                      s1_system, s2_system)
from .schemas import Action, Proposal
from .validator import normalize_claims, validate
from .world import holder_of, load_world, location_of

_ACTION = TypeAdapter(Action)
SYSTEMS = ("S1", "S2", "S3")


def load_episodes(path: str | Path) -> list[dict]:
    return yaml.safe_load(Path(path).read_text())


def load_variants(path: str | Path, index: int) -> dict:
    """(episode, turn) -> hand-accepted paraphrase number ``index``. Turns whose
    variant was rejected keep the original line."""
    data = yaml.safe_load(Path(path).read_text())
    out = {}
    for ep, turns in data.items():
        if ep.startswith("_"):
            continue
        for t, v in turns.items():
            vs = v["variants"]
            if index < len(vs) and vs[index].get("ok") is True:
                out[(ep, int(t))] = vs[index]["text"]
    return out


def snapshot(g) -> dict:
    """Full ground-truth state after a turn."""
    def of_type(t):
        return [n for n, d in g.nodes(data=True) if d.get("type") == t]
    return {
        "holders": {i: holder_of(g, i) for i in of_type("item")},
        "at": {a: location_of(g, a) for a in of_type("npc") + of_type("player")},
        "stages": {q: g.nodes[q]["stage"] for q in of_type("quest")},
        "player_knows": sorted(v for _, v, k in g.out_edges("player", keys=True) if k == "knows"),
    }


def check_state(snap: dict, expected: dict | None) -> list[str]:
    errors = []
    for section, pairs in (expected or {}).items():
        for key, want in pairs.items():
            got = snap[section].get(key)
            if got != want:
                errors.append(f"{section}.{key}: expected {want}, got {got}")
    return errors


def apply_world(engine: Engine, turn: dict, t: int) -> list:
    acts = [_ACTION.validate_python(a) for a in turn.get("world", [])]
    ok, problems = engine.commit(acts, turn=t)
    if not ok:
        raise ValueError(f"turn {t}: scripted world actions are illegal: {problems}")
    return acts


MAX_RETRIES = 2  # S3 regenerations after the first proposal (plan: 2, then fallback)


def turn_violations(g, prop, scripted: list) -> list:
    """Validator result for a turn, ignoring actions that duplicate this turn's
    scripted world actions (see illegal_actions)."""
    kept = [a for a in prop.actions if a not in scripted]
    return validate(g, prop.model_copy(update={"actions": kept}))


def illegal_actions(g, proposed: list, scripted: list) -> list:
    """Proposed actions that break preconditions. An action identical to one
    the script applied this turn is the NPC narrating the scripted event (e.g.
    handing over the lens), so it is not counted as illegal."""
    return [v for a in proposed if a not in scripted for v in check_action(g, a)]


# "text": assistant turns stored as the bare dialogue (default).
# "json": stored as the proposal JSON. A/B on e01-e03 (2026-11-24) showed json
# history doubled schema failures, so text is the default.
HISTORY_FORMAT = "text"


def assistant_message(prop) -> dict:
    """Chat-history entry for the NPC's own turn (see HISTORY_FORMAT)."""
    if HISTORY_FORMAT == "json":
        content = json.dumps({"npc": prop.npc, "dialogue": prop.dialogue,
                              "actions": [a.model_dump() for a in prop.actions],
                              "claims": [[c.subject, c.relation, c.object] for c in prop.claims]})
    else:
        content = prop.dialogue
    return {"role": "assistant", "content": content}


def system_prompt(system: str, g, npc: str, events, s1_cache: dict) -> str:
    if system == "S1":
        return s1_cache[npc]
    return s2_system(g, build_context(g, npc, events))


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def run_episode(ep: dict, world_path: str, system: str, llm, out_dir: Path,
                player_lines: dict | None = None) -> list[dict]:
    g, _ = load_world(world_path)
    log = EventLog(out_dir / f"{ep['id']}_{system}_events.jsonl")
    log.path.write_text("")
    eng = Engine(g, log)
    s1_cache = {n: s1_system(g, n) for n, d in g.nodes(data=True) if d.get("type") == "npc"}
    history: dict[str, list] = {}
    records = []
    for t, turn in enumerate(ep["turns"], start=1):
        timing = {}
        t_start = time.perf_counter()
        scripted = apply_world(eng, turn, t)
        timing["world"] = time.perf_counter() - t_start
        snap = snapshot(eng.g)
        gt_errors = check_state(snap, turn.get("state"))

        npc = turn["npc"]
        player = (player_lines or {}).get((ep["id"], t), turn["player"])
        t0 = time.perf_counter()
        sys_prompt = system_prompt(system, eng.g, npc, log.read(), s1_cache)
        timing["context"] = time.perf_counter() - t0

        msgs = history.get(npc, []) + [{"role": "user", "content": player}]
        prop, rec = llm.propose(sys_prompt, msgs, npc, PROMPT_VERSION)
        prop = prop.model_copy(update={"claims": normalize_claims(eng.g, prop.claims)})
        recs = [rec]
        t0 = time.perf_counter()
        violations = turn_violations(eng.g, prop, scripted)
        val_time = time.perf_counter() - t0

        # S3: rejected proposals go back with the validator's reasons, at most
        # MAX_RETRIES times; then a safe fallback line and no world change.
        drafts = []
        if system == "S3":
            convo = list(msgs)
            while violations and len(drafts) < MAX_RETRIES:
                drafts.append({"dialogue": prop.dialogue,
                               "claims": [[c.subject, c.relation, c.object] for c in prop.claims],
                               "actions": [a.model_dump() for a in prop.actions],
                               "violations": [v.model_dump() for v in violations]})
                convo += [assistant_message(prop),
                          {"role": "user", "content": feedback_message(violations)}]
                prop, rec = llm.propose(sys_prompt, convo, npc, PROMPT_VERSION)
                prop = prop.model_copy(update={"claims": normalize_claims(eng.g, prop.claims)})
                recs.append(rec)
                t0 = time.perf_counter()
                violations = turn_violations(eng.g, prop, scripted)
                val_time += time.perf_counter() - t0
            if violations:
                drafts.append({"dialogue": prop.dialogue,
                               "claims": [[c.subject, c.relation, c.object] for c in prop.claims],
                               "actions": [a.model_dump() for a in prop.actions],
                               "violations": [v.model_dump() for v in violations]})
                prop = Proposal(npc=npc, dialogue=FALLBACK_LINE)
                violations = []
        timing["llm"] = sum(r.latency_s for r in recs)
        timing["validate"] = val_time
        # Sum of stages; wall time would also count rate-limit sleeps.
        timing["total"] = sum(timing[k] for k in ("world", "context", "llm", "validate"))
        timing["wall"] = time.perf_counter() - t_start

        illegal = illegal_actions(eng.g, prop.actions, scripted)
        history[npc] = msgs + [assistant_message(prop)]
        records.append({
            "episode": ep["id"], "system": system, "turn": t, "npc": npc,
            "player": player, "dialogue": prop.dialogue,
            "claims": [[c.subject, c.relation, c.object] for c in prop.claims],
            "actions": [a.model_dump() for a in prop.actions],
            "violations": [v.model_dump() for v in violations],
            "n_actions": len(prop.actions), "n_illegal": len(illegal),
            "n_contradictions": sum(v.code == "contradiction" for v in violations),
            "n_unknown_fact": sum(v.code == "unknown_fact" for v in violations),
            "probe": turn.get("probe"),
            "probe_result": score_probe(turn.get("probe"), prop, violations, eng.g, player),
            "ground_truth": snap, "ground_truth_errors": gt_errors,
            "schema_error": " ## ".join(r.parse_error for r in recs if r.parse_error) or None,
            "schema_failures": sum(r.schema_failures for r in recs),
            "fallback": any(r.fallback for r in recs),
            "dropped": [d for r in recs for d in r.dropped],
            "s3_drafts": drafts, "s3_retries": max(0, len(recs) - 1),
            "s3_fallback": system == "S3" and prop.dialogue == FALLBACK_LINE and bool(drafts),
            "timing": timing,
            "tokens": [sum(r.prompt_tokens for r in recs), sum(r.completion_tokens for r in recs)],
        })
    return records


def run(episodes_path: str, world_path: str, systems, seeds, llm_factory,
        out_root: str = "runs", only: list[str] | None = None, tag: str = "",
        player_lines: dict | None = None) -> Path:
    episodes = [e for e in load_episodes(episodes_path) if not only or e["id"] in only]
    run_id = time.strftime("%Y%m%d-%H%M%S") + (f"-{tag}" if tag else "")
    out = Path(out_root) / run_id
    out.mkdir(parents=True, exist_ok=True)
    all_turns, stopped = [], None
    llm = None
    try:
        for seed in seeds:
            llm = llm_factory(seed, out / "calls.jsonl")
            for system in systems:
                for ep in episodes:
                    recs = run_episode(ep, world_path, system, llm, out, player_lines)
                    for r in recs:
                        r["seed"] = seed
                    all_turns += recs
                    with (out / "turns.jsonl").open("a") as fh:
                        for r in recs:
                            fh.write(json.dumps(r) + "\n")
    except DailyQuotaExceeded as e:
        # Keep completed episodes; the summary is marked incomplete.
        stopped = f"daily quota exceeded: {e}"
    config = {"model": getattr(llm, "model", None), "incomplete": stopped,
              "regen_version": REGEN_VERSION, "s3_max_retries": MAX_RETRIES, "prompt_version": PROMPT_VERSION,
              "temperature": getattr(llm, "temperature", None), "seeds": list(seeds),
              "reasoning_effort": getattr(llm, "reasoning_effort", None), "systems": list(systems),
              "history_format": HISTORY_FORMAT,
              "player_lines": "variants" if player_lines else "original",
              "episodes": [e["id"] for e in episodes], "world": world_path,
              "git_commit": git_commit()}
    summary = {s: summarize([t for t in all_turns if t["system"] == s])
               for s in systems if any(t["system"] == s for t in all_turns)}
    (out / "config.json").write_text(json.dumps(config, indent=2))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    return out
