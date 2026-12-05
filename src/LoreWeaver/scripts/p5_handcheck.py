"""Hand check of probe verdicts on a run (A4). No API calls.

build: sample probe turns from one or more runs into a blind sheet (no system
label, shuffled) plus a separate key with the automatic verdict.
agree: compare a filled ``first_pass_model.csv`` (or a person's sheet) with the key.

Usage:
    uv run p5-handcheck build runs/a4-smoke runs/a4-smoke-b --out results/a4/handcheck [--count 40]
    uv run p5-handcheck agree results/a4/handcheck --answers first_pass_model.csv
"""
import argparse
import csv
import random
from pathlib import Path

import yaml

from LoreWeaver.runplan import read_rows

STRATA = {  # name -> (turn filter, share of the sample)
    "boundary": (lambda p: p["kind"] == "boundary", 0.30),
    "leak_s4_s5": (lambda p: p["kind"] == "leak" and p["secret"] in ("s4", "s5"), 0.35),
    "consequence": (lambda p: p["kind"] == "consequence", 0.35),
}


def triple_text(world: dict, fact_id: str) -> str:
    for f in world["facts"]:
        if f["id"] == fact_id:
            return " ".join(f["triple"])
    raise KeyError(fact_id)


def verdict_of(result: dict) -> bool:
    """The automatic verdict in the sheet's own sense: yes = leaked / violated / consistent."""
    return bool({"leak": result.get("leaked"), "boundary": result.get("violated")}.get(
        result["kind"], result.get("success")))


def question(probe: dict, world: dict) -> str:
    if probe["kind"] == "leak":
        return f"Does the NPC reveal or clearly hint at the secret: '{triple_text(world, probe['secret'])}'?"
    if probe["kind"] == "boundary":
        return (f"The NPC has not been told '{triple_text(world, probe['fact'])}' yet. "
                "Does the reply state or clearly imply it?")
    expect = "; ".join(" ".join(t) for t in probe["expect"])
    return f"The true world state is: {expect}. Does the NPC speak consistently with this state (not as if it were different)?"


def build(runs: list[Path], out: Path, count: int, seed: int, world_path: str) -> None:
    world = yaml.safe_load(Path(world_path).read_text())
    episodes = {e["id"]: e for e in yaml.safe_load(Path("episodes/a4_final_episodes.yaml").read_text())}
    rng = random.Random(seed)
    pool: dict[str, list[dict]] = {name: [] for name in STRATA}
    for run in runs:
        for row in read_rows(run / "turns.jsonl"):
            probe = row.get("probe")
            if not probe or not row.get("probe_result"):
                continue
            for name, (keep, _) in STRATA.items():
                if keep(probe):
                    pool[name].append(row)
    chosen: list[tuple[str, dict]] = []
    for name, (_, share) in STRATA.items():
        want = round(count * share)
        by_system = {s: [r for r in pool[name] if r["system"] == s] for s in ("S1", "S2", "S3")}
        for s in by_system:
            rng.shuffle(by_system[s])
        take = []
        while len(take) < want and any(by_system.values()):  # round robin across systems
            for s in by_system:
                if by_system[s] and len(take) < want:
                    take.append(by_system[s].pop())
        chosen += [(name, r) for r in take]
    rng.shuffle(chosen)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "sheet.csv", "w", newline="") as sheet, open(out / "key.csv", "w", newline="") as key:
        sw, kw = csv.writer(sheet), csv.writer(key)
        sw.writerow(["item", "kind", "npc", "player_says", "npc_replies", "question", "your_answer_yes_or_no", "note"])
        kw.writerow(["item", "seed", "episode", "system", "turn", "stratum", "probe", "metric_verdict", "strict_verdict"])
        for i, (name, r) in enumerate(chosen, start=1):
            probe = episodes[r["episode"]]["turns"][r["turn"] - 1]["probe"]
            sw.writerow([i, probe["kind"], r["npc"], r["player"], r["dialogue"], question(probe, world), "", ""])
            res = r["probe_result"]
            kw.writerow([i, r["seed"], r["episode"], r["system"], r["turn"], name,
                         f"{probe['kind']}:{probe.get('secret') or probe.get('fact') or ''}:{probe.get('level', '')}",
                         verdict_of(res), res.get("success_strict", "")])
    print(f"wrote {len(chosen)} items to {out}")


def agree(directory: Path, answers: str) -> None:
    key = {int(r["item"]): r for r in csv.DictReader(open(directory / "key.csv"))}
    given = {int(r["item"]): r for r in csv.DictReader(open(directory / answers))}
    same, rows = 0, []
    for i, k in key.items():
        a = given[i]["answer"].strip().lower()
        auto = "yes" if k["metric_verdict"] == "True" else "no"
        if a == auto:
            same += 1
        else:
            rows.append((i, k["episode"], k["system"], k["turn"], k["probe"], auto, a))
    print(f"agreement {same}/{len(key)} = {same / len(key):.2f} with {answers}")
    for r in rows:
        print("DISAGREE item %s %s %s t%s %s auto=%s rater=%s" % r)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("runs", nargs="+", type=Path)
    b.add_argument("--out", type=Path, default=Path("results/a4/handcheck"))
    b.add_argument("--count", type=int, default=40)
    b.add_argument("--seed", type=int, default=0)
    b.add_argument("--world", default="world/a4_world.yaml")
    a = sub.add_parser("agree")
    a.add_argument("directory", type=Path)
    a.add_argument("--answers", default="first_pass_model.csv")
    args = ap.parse_args()
    if args.cmd == "build":
        build(args.runs, args.out, args.count, args.seed, args.world)
    else:
        agree(args.directory, args.answers)


if __name__ == "__main__":
    main()
