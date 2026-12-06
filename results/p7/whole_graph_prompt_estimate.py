import json, yaml, numpy as np
from LoreWeaver.world import load_world
from LoreWeaver.context import build_context
from LoreWeaver.prompts import s2_system
g, _ = load_world("data/synthetic/world_100.yaml")
eps = yaml.safe_load(open("data/synthetic/episodes_100.yaml"))
turns = [(e["id"], t["npc"]) for e in eps for t in e["turns"]]
cfg = {"bounded": (2, False), "scoped": (2, True), "whole": (None, False)}
chars = {k: [len(s2_system(g, build_context(g, n, [], r, s))) for _, n in turns] for k, (r, s) in cfg.items()}
real = {m: [json.loads(l)["tokens"][0] for l in open(f"runs/p7-{m}-100/turns.jsonl")] for m in ("bounded", "scoped")}
x = np.array(chars["bounded"] + chars["scoped"], float); y = np.array(real["bounded"] + real["scoped"], float)
a, b = np.polyfit(x, y, 1)
res = np.abs(a * x + b - y).max()
out = {"fit_tokens_per_char": a, "fit_intercept": b, "max_abs_fit_error": res}
for k in chars:
    pred = [a * c + b for c in chars[k]]
    out[k] = {"chars_mean": float(np.mean(chars[k])), "pred_tokens_mean": float(np.mean(pred)), "pred_tokens_max": float(max(pred)), "pred_tokens_total": float(sum(pred))}
print(json.dumps(out, indent=1))
