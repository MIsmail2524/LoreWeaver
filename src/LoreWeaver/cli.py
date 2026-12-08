"""Command-line interface.

  uv run loreweaver play --npc mara --system S3   # talk to one NPC
  uv run loreweaver run --systems S1 --seeds 0 1  # scripted episodes
  uv run loreweaver serve --offline               # web UI (stub model, no key)
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from rich.console import Console
from rich.table import Table

from .harness import run
from .llm import LLM
from .prompts import PROMPT_VERSION, s1_system
from .validator import validate
from .world import load_world

console = Console()


def play(args) -> None:
    """Interactive chat with one NPC. S3 validates each proposal, retries with
    the validator's reasons, and commits accepted actions through the engine
    (the only write path, D1). S1/S2 never change the world here."""
    from .context import build_context
    from .engine import Engine
    from .eventlog import EventLog
    from .harness import MAX_RETRIES, assistant_message
    from .prompts import FALLBACK_LINE, feedback_message, s2_system
    from .schemas import Proposal
    from .validator import normalize_claims

    g, _ = load_world(args.world)
    log = EventLog(f"runs/play/{time.strftime('%Y%m%d-%H%M%S')}_events.jsonl")
    eng = Engine(g, log)
    llm = LLM(model=args.model, temperature=args.temperature, seed=args.seed,
              log_path="runs/play/calls.jsonl", provider=args.provider)
    history: list[dict] = []
    console.print(f"[bold]Talking to {g.nodes[args.npc]['name']}[/] ({args.system}). "
                  "Empty line quits.")
    turn = 0
    while True:
        line = console.input("[cyan]you> [/]").strip()
        if not line:
            break
        turn += 1
        system = (s1_system(eng.g, args.npc) if args.system == "S1"
                  else s2_system(eng.g, build_context(eng.g, args.npc, log.read())))
        msgs = history + [{"role": "user", "content": line}]
        convo, tries = list(msgs), 0
        while True:
            prop, rec = llm.propose(system, convo, args.npc, PROMPT_VERSION)
            prop = prop.model_copy(update={"claims": normalize_claims(eng.g, prop.claims)})
            violations = validate(eng.g, prop)
            for v in violations:
                console.print(f"  [red]{v.code}[/]: {v.detail}")
            if args.system != "S3" or not violations:
                break
            if tries == MAX_RETRIES:
                prop = Proposal(npc=args.npc, dialogue=FALLBACK_LINE)
                break
            tries += 1
            console.print(f"  [yellow]regenerating ({tries}/{MAX_RETRIES})[/]", style="dim")
            convo += [assistant_message(prop),
                      {"role": "user", "content": feedback_message(violations)}]
        history = msgs + [assistant_message(prop)]
        console.print(f"[green]{args.npc}>[/] {prop.dialogue}")
        console.print(f"  claims={[(c.subject, c.relation, c.object) for c in prop.claims]}",
                      style="dim")
        if args.system == "S3" and prop.actions:
            ok, problems = eng.commit(prop.actions, turn=turn)
            console.print(f"  committed {[a.type for a in prop.actions]}" if ok
                          else f"  [red]not committed[/]: {problems}")


def serve_cmd(args) -> None:
    """Web UI: a small text adventure over the engine (see webapp.py)."""
    from . import webapp
    data_dir = Path(args.data_dir)
    if args.offline:
        llm = webapp.OfflineLanguageModel(args.world)
    else:
        try:
            llm = LLM(model=args.model, temperature=args.temperature, seed=args.seed,
                      log_path=data_dir / "calls.jsonl", provider=args.provider)
        except (RuntimeError, ValueError) as e:
            raise SystemExit(f"{e}\nStart with --offline to try the UI without an API key.")
    app = webapp.App(llm, world_path=args.world, data_dir=data_dir,
                     saves_dir=args.saves or None)
    webapp.serve(app, args.host, args.port)


def _fmt(r):
    if r is None or r.get("rate") is None:
        return "-"
    return f"{r['rate']:.2f} ({r['k']}/{r['n']})"


def run_cmd(args) -> None:
    from . import harness
    harness.HISTORY_FORMAT = args.history
    lines = (harness.load_variants(args.variants_file, args.variant)
             if args.variant is not None else None)
    if args.resume and not args.out:
        raise SystemExit("--resume needs --out pointing at the run directory to continue")
    out = run(args.episodes, args.world, args.systems, args.seeds,
              lambda seed, log: LLM(model=args.model, temperature=args.temperature,
                                    seed=seed, log_path=log, provider=args.provider),
              only=args.only, tag=args.tag, player_lines=lines,
              output_directory=Path(args.out) if args.out else None,
              resume=args.resume, token_limit=args.stop_after_tokens, memory=args.memory,
              context_radius=None if args.whole_graph else args.context_radius,
              scope_entities=args.scope_entities)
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
    for key in ("s3_turns_regenerated", "s3_fallback_rate", "illegal_action_rate", "contradiction_rate", "unknown_fact_rate", "leak_rate",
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
    ap.add_argument("--provider", choices=["groq", "gemini", "ollama"], default=None,
                    help="API provider (default: LW_PROVIDER in .env, else groq); "
                         "groq needs GROQ_API_KEY, gemini needs GEMINI_API_KEY")
    ap.add_argument("--model", default=None,
                    help="model id (default: LW_MODEL in .env, else the provider's default)")
    ap.add_argument("--temperature", type=float, default=0.7)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("play")
    p.add_argument("--npc", default="mara")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--system", choices=["S1", "S2", "S3"], default="S3")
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
    r.add_argument("--out", default=None,
                   help="run directory to write to (needed to resume a run)")
    r.add_argument("--resume", action="store_true",
                   help="continue the run in --out, skipping units that are already complete")
    r.add_argument("--memory", choices=["graph", "summary", "embedding", "summary+embedding"], default="graph",
                   help="memory ablation: extra context beyond the graph (S2 and S3 only)")
    r.add_argument("--context-radius", type=int, default=2,
                   help="hops of neighbourhood in the S2/S3 prompt (default 2)")
    r.add_argument("--whole-graph", action="store_true",
                   help="scaling baseline: put every physical and quest edge of the world in the prompt")
    r.add_argument("--scope-entities", action="store_true",
                   help="list only the entity ids the NPC can see in the prompt, so it stops growing with the world")
    r.add_argument("--stop-after-tokens", type=int, default=None,
                   help="stop between units before this many tokens are used in this invocation")
    r.set_defaults(func=run_cmd)
    w = sub.add_parser("serve", help="web UI: play the world in a browser")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8000)
    w.add_argument("--offline", action="store_true",
                   help="use a built-in stub model instead of an API (no key needed)")
    w.add_argument("--seed", type=int, default=0)
    w.add_argument("--data-dir", default="runs/web",
                   help="where the SQLite database and per-session event logs go")
    w.add_argument("--saves", default="saves",
                   help="folder of demo save games to import at start-up (see saves.py); '' to skip")
    w.set_defaults(func=serve_cmd)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
