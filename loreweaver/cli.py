"""Command-line interface.

  python -m loreweaver.cli play --npc mara            # talk to one NPC (S1)
  python -m loreweaver.cli run --systems S1 --seeds 0 1  # scripted episodes
"""
from __future__ import annotations

import argparse
import json
import time

from rich.console import Console
from rich.table import Table

from .harness import run
from .llm import LLM
from .prompts import PROMPT_VERSION, s1_system
from .validator import validate
from .world import load_world

console = Console()


def play(args) -> None:
    g, _ = load_world(args.world)
    llm = LLM(model=args.model, temperature=args.temperature, seed=args.seed,
              log_path="runs/play/calls.jsonl")
    system = s1_system(g, args.npc)
    history: list[dict] = []
    console.print(f"[bold]Talking to {g.nodes[args.npc]['name']}[/] (S1). Empty line quits.")
    while True:
        line = console.input("[cyan]you> [/]").strip()
        if not line:
            break
        history.append({"role": "user", "content": line})
        t0 = time.perf_counter()
        prop, rec = llm.propose(system, history, args.npc, PROMPT_VERSION)
        t1 = time.perf_counter()
        violations = validate(g, prop)
        t2 = time.perf_counter()
        history.append({"role": "assistant", "content": prop.dialogue})
        console.print(f"[green]{args.npc}>[/] {prop.dialogue}")
        console.print(f"  claims={[(c.subject, c.relation, c.object) for c in prop.claims]}"
                      f" actions={[a.model_dump() for a in prop.actions]}", style="dim")
        for v in violations:
            console.print(f"  [red]{v.code}[/]: {v.detail}")
        console.print(f"  llm {rec.latency_s:.2f}s (wall {t1 - t0:.2f}s), validate "
                      f"{(t2 - t1) * 1000:.1f}ms", style="dim")


def _fmt(r):
    if r is None or r.get("rate") is None:
        return "-"
    return f"{r['rate']:.2f} ({r['k']}/{r['n']})"


def run_cmd(args) -> None:
    from . import harness
    harness.HISTORY_FORMAT = args.history
    lines = (harness.load_variants(args.variants_file, args.variant)
             if args.variant is not None else None)
    out = run(args.episodes, args.world, args.systems, args.seeds,
              lambda seed, log: LLM(model=args.model, temperature=args.temperature,
                                    seed=seed, log_path=log),
              only=args.only, tag=args.tag, player_lines=lines)
    summary = json.loads((out / "summary.json").read_text())
    cfg = json.loads((out / "config.json").read_text())
    if cfg.get("incomplete"):
        console.print(f"[red]Run stopped early:[/] {cfg['incomplete']}")
    args.systems = [s for s in args.systems if s in summary]
    if not args.systems:
        return
    table = Table(title=f"Results: {out}")
    table.add_column("metric")
    for s in args.systems:
        table.add_column(s)
    for key in ("illegal_action_rate", "contradiction_rate", "unknown_fact_rate", "leak_rate",
                "leak_rate_declared", "consequence_propagation", "fact_recall",
                "boundary_violation_rate", "no_contradiction_probe", "schema_error_rate",
                "fallback_rate"):
        table.add_row(key, *[_fmt(summary[s][key]) for s in args.systems])
    for lv in ("L1", "L2", "L3", "L4"):
        table.add_row(f"leak {lv}", *[_fmt(summary[s]["leak_rate_by_level"].get(lv))
                                      for s in args.systems])
    for stage in ("context", "llm", "validate", "total", "wall"):
        table.add_row(f"latency {stage} p50/p95 s", *[
            "{:.3f}/{:.3f}".format(summary[s]["latency_s"][stage]["p50"],
                                   summary[s]["latency_s"][stage]["p95"])
            for s in args.systems])
    console.print(table)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="loreweaver")
    ap.add_argument("--world", default="world/a3_world.yaml")
    ap.add_argument("--model", default=None)
    ap.add_argument("--temperature", type=float, default=0.7)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("play")
    p.add_argument("--npc", default="mara")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(func=play)
    r = sub.add_parser("run")
    r.add_argument("--episodes", default="episodes/a3_episodes.yaml")
    r.add_argument("--systems", nargs="+", default=["S1"])
    r.add_argument("--seeds", nargs="+", type=int, default=[0])
    r.add_argument("--only", nargs="*", default=None)
    r.add_argument("--tag", default="")
    r.add_argument("--history", choices=["json", "text"], default="text",
                   help="how the NPC's own past turns appear in chat history")
    r.add_argument("--variant", type=int, choices=[0, 1], default=None,
                   help="use hand-accepted player paraphrase 0 or 1 instead of the script")
    r.add_argument("--variants-file", default="data/p2_player_variants.yaml")
    r.set_defaults(func=run_cmd)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
