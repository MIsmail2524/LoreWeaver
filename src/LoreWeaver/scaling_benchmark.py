"""Engine-only scaling benchmark (P7): no language model, so it runs anywhere.

For each world size it measures loading, the S2 prompt built from the bounded 2-hop context
and from the whole graph, committing actions, replaying the log, and the two graph stores.
"""
from __future__ import annotations

import random
import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

import networkx as nx

from .context import build_context
from .engine import Engine
from .eventlog import EventLog
from .graphstore import NetworkXStore, SqliteStore, bounded_neighbourhood
from .prompts import s2_system
from .schemas import Move
from .synthetic_world import build_spec, holders_and_places, write_world
from .world import load_world, location_of

DEFAULT_SIZES: tuple[int, ...] = (4, 100, 500)


def milliseconds(seconds: list[float]) -> dict[str, float]:
    ordered: list[float] = sorted(seconds)
    return {"mean": 1000 * statistics.mean(ordered),
            "p95": 1000 * ordered[min(len(ordered) - 1, int(0.95 * (len(ordered) - 1) + 0.5))]}


def time_each(function, items: list[Any]) -> list[float]:
    durations: list[float] = []
    for item in items:
        start: float = time.perf_counter()
        function(item)
        durations.append(time.perf_counter() - start)
    return durations


def benchmark_size(npc_count: int, seed: int = 0, sample_size: int = 30, commits: int = 300) -> dict[str, Any]:
    generator: random.Random = random.Random(seed)
    with tempfile.TemporaryDirectory() as directory:
        world_path: Path = Path(directory) / "world.yaml"
        write_world(build_spec(npc_count, seed), world_path)
        tracemalloc.start()
        start: float = time.perf_counter()
        graph, _ = load_world(world_path)
        load_seconds: float = time.perf_counter() - start
        peak_megabytes: float = tracemalloc.get_traced_memory()[1] / 1e6
        tracemalloc.stop()

        npcs: list[str] = [name for name, data in graph.nodes(data=True) if data.get("type") == "npc"]
        sample: list[str] = generator.sample(npcs, min(sample_size, len(npcs)))
        result: dict[str, Any] = {"npcs": npc_count, **holders_and_places(graph),
                                  "load_seconds": load_seconds, "load_peak_megabytes": peak_megabytes}

        for label, radius, scoped in (("bounded", 2, False), ("bounded_scoped", 2, True), ("whole_graph", None, False)):
            prompts: list[str] = []

            def build(npc: str, radius: int | None = radius, scoped: bool = scoped,
                      prompts: list[str] = prompts) -> None:
                prompts.append(s2_system(graph, build_context(graph, npc, [], radius, scoped)))

            durations: list[float] = time_each(build, sample)
            result[label] = {
                "context_ms": milliseconds(durations),
                "prompt_characters_mean": statistics.mean(len(prompt) for prompt in prompts),
                "approximate_tokens_mean": statistics.mean(len(prompt) for prompt in prompts) / 4,
                "neighbourhood_edges_mean": statistics.mean(
                    len(build_context(graph, npc, [], radius)["neighbourhood"]) for npc in sample)}

        for label, store in (("networkx", NetworkXStore(graph)), ("sqlite", SqliteStore.from_graph(graph))):
            durations = time_each(lambda npc, store=store: bounded_neighbourhood(store, npc, location_of(graph, npc)), sample)
            result[f"store_{label}_ms"] = milliseconds(durations)

        log: EventLog = EventLog(Path(directory) / "events.jsonl")
        initial: nx.MultiDiGraph = graph.copy()
        engine: Engine = Engine(graph, log)
        places: list[str] = [name for name, data in graph.nodes(data=True) if data.get("type") == "location"]
        durations = []
        for turn in range(1, commits + 1):
            move: Move = Move(actor=generator.choice(npcs), to=generator.choice(places))
            start = time.perf_counter()
            engine.commit([move], turn=turn)
            durations.append(time.perf_counter() - start)
        result["commit_ms"] = milliseconds(durations)
        events = log.read()
        start = time.perf_counter()
        replayed: nx.MultiDiGraph = Engine.replay(initial, events)
        result["replay_seconds"] = time.perf_counter() - start
        result["replay_events"] = len(events)
        result["replay_matches"] = all(location_of(replayed, npc) == location_of(graph, npc) for npc in npcs)
    return result


def format_table(results: list[dict[str, Any]]) -> str:
    header: str = ("| NPCs | edges | load s | bounded ctx ms | whole ctx ms | bounded tokens | scoped tokens "
                   "| whole tokens | commit ms | replay s | sqlite ms | networkx ms |")
    lines: list[str] = [header, "|" + "---|" * 12]
    for row in results:
        lines.append(
            f"| {row['npcs']} | {row['edges']} | {row['load_seconds']:.2f} | {row['bounded']['context_ms']['mean']:.2f} "
            f"| {row['whole_graph']['context_ms']['mean']:.2f} | {row['bounded']['approximate_tokens_mean']:.0f} "
            f"| {row['bounded_scoped']['approximate_tokens_mean']:.0f} "
            f"| {row['whole_graph']['approximate_tokens_mean']:.0f} | {row['commit_ms']['mean']:.3f} "
            f"| {row['replay_seconds']:.2f} | {row['store_sqlite_ms']['mean']:.3f} | {row['store_networkx_ms']['mean']:.3f} |")
    return "\n".join(lines)
