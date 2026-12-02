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
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml
from pydantic import TypeAdapter

from .context import build_context
from .engine import Engine, check_action
from .eventlog import EventLog
from .llm import DailyQuotaExceeded
from .manifest import incompatibilities, provenance, write_json
from .memory import LanguageModelSummariser, NpcMemory, SentenceTransformerEmbedder
from .metrics import score_probe, summarize
from .prompts import (FALLBACK_LINE, PROMPT_VERSION, REGEN_VERSION, feedback_message,
                      s1_system, s2_system)
from .runplan import (RunUnit, append_rows, drop_incomplete_rows, find_complete_units,
                      plan_units, read_rows)
from .schemas import Action, EdgeType, Proposal
from .validator import normalize_claims, validate
from .world import holder_of, load_world, location_of, out_targets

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
        "knows": {npc: sorted(out_targets(g, npc, EdgeType.KNOWS)) for npc in of_type("npc")},
    }


def check_state(snap: dict, expected: dict | None) -> list[str]:
    """Compare ground truth with an episode turn's ``state``. Sections holders, at
    and stages must match exactly. ``knows`` lists facts an NPC must know and
    ``not_knows`` facts it must not know."""
    errors = []
    for section, pairs in (expected or {}).items():
        if section in ("knows", "not_knows"):
            for npc, fact_identifiers in pairs.items():
                for fact in fact_identifiers:
                    known: bool = fact in snap["knows"].get(npc, [])
                    if known != (section == "knows"):
                        errors.append(f"{section}.{npc}: {fact} is {'known' if known else 'not known'}")
            continue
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


def system_prompt(system: str, g, npc: str, events, s1_cache: dict,
                  memory: NpcMemory | None = None, player_line: str = "",
                  context_radius: int | None = 2, scope_entities: bool = False) -> str:
    if system == "S1":
        return s1_cache[npc]
    context: dict = build_context(g, npc, events, context_radius, scope_entities)
    if memory is not None:
        context = memory.extend_context(context, npc, player_line, events)
    return s2_system(g, context)


def make_memory(memory_mode: str, llm, embedder) -> NpcMemory | None:
    """A fresh memory for one episode, or None for the plain graph context."""
    if memory_mode == "graph":
        return None
    summariser = LanguageModelSummariser(llm) if "summary" in memory_mode else None
    return NpcMemory(memory_mode, summariser=summariser,
                     embedder=embedder if "embedding" in memory_mode else None)


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def run_episode(ep: dict, world_path: str, system: str, llm, out_dir: Path,
                player_lines: dict | None = None, seed: int | None = None,
                memory_mode: str = "graph", embedder=None, context_radius: int | None = 2,
                scope_entities: bool = False) -> list[dict]:
    g, _ = load_world(world_path)
    # With several seeds, each unit needs its own event log or later seeds overwrite earlier ones.
    seed_part = "" if seed is None else f"_seed{seed}"
    log = EventLog(out_dir / f"{ep['id']}_{system}{seed_part}_events.jsonl")
    log.path.write_text("")
    eng = Engine(g, log)
    s1_cache = {n: s1_system(g, n) for n, d in g.nodes(data=True) if d.get("type") == "npc"}
    history: dict[str, list] = {}
    memory: NpcMemory | None = make_memory(memory_mode, llm, embedder) if system != "S1" else None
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
        sys_prompt = system_prompt(system, eng.g, npc, log.read(), s1_cache, memory, player, context_radius, scope_entities)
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
        # The first call is generation; later calls (S3 only) are regenerations.
        timing["generation"] = recs[0].latency_s
        timing["regeneration"] = sum(r.latency_s for r in recs[1:])
        timing["validate"] = val_time
        # Sum of stages; wall time would also count rate-limit sleeps.
        timing["total"] = sum(timing[k] for k in ("world", "context", "llm", "validate"))
        timing["wall"] = time.perf_counter() - t_start

        illegal = illegal_actions(eng.g, prop.actions, scripted)
        history[npc] = msgs + [assistant_message(prop)]
        memory_tokens: int = memory.after_turn(eng.g, t, log.read()) if memory else 0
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
            "tokens": [sum(r.prompt_tokens for r in recs),
                       sum(r.completion_tokens for r in recs) + memory_tokens],
            "memory_tokens": memory_tokens,
            "memory": memory.turn_info() if memory else None,
        })
    return records


TURNS_FILE_NAME: str = "turns.jsonl"
CONFIG_FILE_NAME: str = "config.json"
SUMMARY_FILE_NAME: str = "summary.json"
CALLS_FILE_NAME: str = "calls.jsonl"
ERRORS_FILE_NAME: str = "errors.jsonl"
MAX_UNIT_ATTEMPTS: int = 2  # a unit that raises is retried once, then skipped and recorded


def current_time_text() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def prepare_output_directory(output_directory: Path | None, output_root: str, tag: str,
                             resume: bool) -> Path:
    """Create the run directory. Existing results are only continued on request."""
    if output_directory is None:
        run_name: str = time.strftime("%Y%m%d-%H%M%S")
        if tag:
            run_name = f"{run_name}-{tag}"
        output_directory = Path(output_root) / run_name
    output_directory.mkdir(parents=True, exist_ok=True)
    if read_rows(output_directory / TURNS_FILE_NAME) and not resume:
        raise ValueError(f"{output_directory} already holds results; pass resume=True to continue it")
    return output_directory


def build_manifest(llm: Any, systems: list[str], seeds: list[int], episode_identifiers: list[str],
                   world_path: str, episodes_path: str, player_lines: dict | None,
                   memory_mode: str = "graph", context_radius: int | None = 2,
                   scope_entities: bool = False) -> dict[str, Any]:
    """Settings and provenance of a run, written before the first unit starts."""
    manifest: dict[str, Any] = {
        "status": "running",
        "incomplete": None,
        "started_at": current_time_text(),
        "provider": getattr(llm, "provider", None),
        "model": getattr(llm, "model", None),
        "temperature": getattr(llm, "temperature", None),
        "reasoning_effort": getattr(llm, "reasoning_effort", None),
        "prompt_version": PROMPT_VERSION,
        "regen_version": REGEN_VERSION,
        "s3_max_retries": MAX_RETRIES,
        "history_format": HISTORY_FORMAT,
        "player_lines": "variants" if player_lines else "original",
        "memory": memory_mode,
        "context_radius": context_radius,
        "scope_entities": scope_entities,
        "systems": list(systems),
        "seeds": list(seeds),
        "episodes": list(episode_identifiers),
        "world": world_path,
    }
    manifest.update(provenance(world_path, episodes_path))
    return manifest


def play_unit(unit: RunUnit, episode: dict, world_path: str, llm: Any, output_directory: Path,
              player_lines: dict | None, memory_mode: str = "graph", embedder=None,
              context_radius: int | None = 2, scope_entities: bool = False) -> list[dict] | None:
    """Play one unit. A failure is recorded and retried once; None means it was skipped.

    A daily quota error is not retried: it ends the whole run.
    """
    for attempt in range(1, MAX_UNIT_ATTEMPTS + 1):
        try:
            rows: list[dict] = run_episode(episode, world_path, unit.system, llm, output_directory,
                                           player_lines, seed=unit.seed, memory_mode=memory_mode,
                                           embedder=embedder, context_radius=context_radius,
                                           scope_entities=scope_entities)
        except DailyQuotaExceeded:
            raise
        except Exception as error:  # any other failure must not lose the finished units
            failure: dict[str, Any] = {
                "seed": unit.seed, "episode": unit.episode_identifier, "system": unit.system,
                "attempt": attempt, "error": repr(error),
            }
            with (output_directory / ERRORS_FILE_NAME).open("a") as error_file:
                error_file.write(f"{json.dumps(failure)}\n")
            continue
        for row in rows:
            row["seed"] = unit.seed
        return rows
    return None


def summarize_rows(rows: list[dict], systems: list[str]) -> dict[str, dict]:
    """Metrics per system, for the systems that have at least one stored turn."""
    summary: dict[str, dict] = {}
    for system in systems:
        system_rows: list[dict] = [row for row in rows if row["system"] == system]
        if system_rows:
            summary[system] = summarize(system_rows)
    return summary


def run(episodes_path: str, world_path: str, systems: list[str], seeds: list[int],
        llm_factory: Callable[[int, Path], Any], out_root: str = "runs",
        only: list[str] | None = None, tag: str = "", player_lines: dict | None = None,
        output_directory: Path | None = None, resume: bool = False,
        token_limit: int | None = None, memory: str = "graph", embedder=None,
        context_radius: int | None = 2, scope_entities: bool = False) -> Path:
    """Run every (seed, episode, system) unit and return the run directory.

    ``resume`` skips units already complete in ``turns.jsonl`` and refuses to
    continue if code, data or settings differ from the stored manifest.
    ``token_limit`` stops cleanly, between units, before the next unit would
    probably pass the limit for this invocation.
    """
    episodes: list[dict] = [e for e in load_episodes(episodes_path) if not only or e["id"] in only]
    episode_identifiers: list[str] = [episode["id"] for episode in episodes]
    episodes_by_identifier: dict[str, dict] = {episode["id"]: episode for episode in episodes}
    turn_counts: dict[str, int] = {episode["id"]: len(episode["turns"]) for episode in episodes}

    directory: Path = prepare_output_directory(output_directory, out_root, tag, resume)
    turns_path: Path = directory / TURNS_FILE_NAME
    config_path: Path = directory / CONFIG_FILE_NAME
    calls_path: Path = directory / CALLS_FILE_NAME
    drop_incomplete_rows(turns_path, turn_counts)
    if "embedding" in memory and embedder is None:
        embedder = SentenceTransformerEmbedder()  # needs `uv sync --extra models` and the model download

    language_models: dict[int, Any] = {seeds[0]: llm_factory(seeds[0], calls_path)}
    manifest: dict[str, Any] = build_manifest(language_models[seeds[0]], systems, seeds,
                                              episode_identifiers, world_path, episodes_path,
                                              player_lines, memory, context_radius, scope_entities)
    if resume and config_path.exists():
        stored: dict[str, Any] = json.loads(config_path.read_text())
        problems: list[str] = incompatibilities(stored, manifest)
        if problems:
            joined_problems: str = "; ".join(problems)
            raise ValueError(f"cannot resume {directory}: {joined_problems}")
        manifest["started_at"] = stored.get("started_at", manifest["started_at"])
    write_json(config_path, manifest)

    finished_units: set[RunUnit] = find_complete_units(read_rows(turns_path), turn_counts)
    planned_units: list[RunUnit] = plan_units(seeds, episode_identifiers, systems)
    stop_reason: str | None = None
    tokens_used: int = 0
    largest_unit_tokens: int = 0
    for unit in planned_units:
        if unit in finished_units:
            continue
        if token_limit is not None and tokens_used + largest_unit_tokens > token_limit:
            stop_reason = f"token limit reached: {tokens_used} of {token_limit} tokens used"
            break
        if unit.seed not in language_models:
            language_models[unit.seed] = llm_factory(unit.seed, calls_path)
        try:
            rows: list[dict] | None = play_unit(unit, episodes_by_identifier[unit.episode_identifier],
                                                world_path, language_models[unit.seed], directory,
                                                player_lines, memory, embedder, context_radius, scope_entities)
        except DailyQuotaExceeded as error:
            stop_reason = f"daily quota exceeded: {error}"
            break
        if rows is None:
            continue
        append_rows(turns_path, rows)
        unit_tokens: int = sum(sum(row["tokens"]) for row in rows)
        tokens_used += unit_tokens
        largest_unit_tokens = max(largest_unit_tokens, unit_tokens)

    all_rows: list[dict] = read_rows(turns_path)
    complete_units: set[RunUnit] = find_complete_units(all_rows, turn_counts)
    missing_units: list[RunUnit] = [unit for unit in planned_units if unit not in complete_units]
    if stop_reason is None and missing_units:
        stop_reason = f"{len(missing_units)} units failed and were skipped; see {ERRORS_FILE_NAME}"
    manifest["status"] = "incomplete" if missing_units else "complete"
    manifest["incomplete"] = stop_reason
    manifest["missing_units"] = [asdict(unit) for unit in missing_units]
    manifest["finished_at"] = current_time_text()
    manifest["tokens_used_this_invocation"] = tokens_used
    manifest["tokens_used_total"] = sum(sum(row["tokens"]) for row in all_rows)
    write_json(config_path, manifest)
    write_json(directory / SUMMARY_FILE_NAME, summarize_rows(all_rows, systems))
    return directory
