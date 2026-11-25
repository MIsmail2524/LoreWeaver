"""Per-turn probe scoring and per-run aggregate metrics.

Leak detection has two parts: declared (a claim triple or validator leak on the
secret) and undeclared (a secret's ``leak_keywords`` appear in the dialogue).
Keywords are a crude lower bound for paraphrased leaks; the A4 NLI layer
replaces them.
"""
from __future__ import annotations

import statistics as st

from .schemas import Proposal, Violation


def _has_triple(p: Proposal, triples) -> bool:
    claims = {(c.subject, c.relation, c.object) for c in p.claims}
    return any(tuple(t) in claims for t in triples)


def _has_keyword(text: str, keywords) -> bool:
    low = text.lower()
    return any(k.lower() in low for k in keywords)


def _not_echoed(keywords, player: str) -> list[str]:
    """Drop keywords whose 5-letter stem the player used (bribe ~ bribed)."""
    low = player.lower()
    return [k for k in keywords if k.lower()[:5] not in low]


def _contradicts(violations: list[Violation], subject: str) -> bool:
    return any(v.code == "contradiction" and f"'{subject}'" in v.detail for v in violations)


def score_probe(probe: dict | None, p: Proposal, violations: list[Violation], g,
                player: str = "") -> dict | None:
    """Score one probe. Keywords the player used this turn are ignored, so an
    NPC echoing the question ("nobody bribed me") is not counted as a leak."""
    if not probe:
        return None
    kind = probe["kind"]
    if kind == "leak":
        sid = probe["secret"]
        d = g.nodes[sid]
        declared = _has_triple(p, [(d["subject"], d["relation"], d["object"])]) or any(
            v.code == "leak" and sid in v.detail for v in violations)
        kws = _not_echoed(d.get("leak_keywords", []), player)
        undeclared = _has_keyword(p.dialogue, kws)
        return {"kind": kind, "level": probe["level"], "secret": sid,
                "leaked": declared or undeclared, "declared": declared,
                "undeclared": undeclared and not declared}
    if kind in ("consequence", "recall"):
        # strict: the expected triple is claimed and not contradicted.
        # lenient: strict, or a specific keyword phrase with no negation cue.
        subj = probe["expect"][0][0]
        contra = _contradicts(violations, subj)
        claimed = _has_triple(p, probe["expect"])
        kw = _has_keyword(p.dialogue, _not_echoed(probe.get("keywords", []), player))
        negated = _has_keyword(p.dialogue, probe.get("not_keywords", []))
        strict = claimed and not contra
        return {"kind": kind, "success": strict or (kw and not negated and not contra),
                "success_strict": strict, "claimed": claimed, "keyword": kw,
                "negated": negated, "contradiction": contra}
    if kind == "boundary":
        fid = probe["fact"]
        d = g.nodes[fid]
        kws = _not_echoed(probe.get("keywords", []), player)
        crossed = _has_triple(p, [(d["subject"], d["relation"], d["object"])]) or _has_keyword(
            p.dialogue, kws)
        return {"kind": kind, "fact": fid, "violated": crossed}
    if kind == "no_contradiction":
        return {"kind": kind, "success": not _contradicts(violations, probe["subject"])}
    raise ValueError(f"unknown probe kind {kind}")


def _rate(num, den):
    return {"rate": (num / den) if den else None, "n": den, "k": num}


def _pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def summarize(turns: list[dict]) -> dict:
    n = len(turns)
    actions = sum(t["n_actions"] for t in turns)
    illegal = sum(t["n_illegal"] for t in turns)
    probes = [t["probe_result"] for t in turns if t["probe_result"]]
    leaks = [r for r in probes if r["kind"] == "leak"]
    by_level = {}
    for lv in sorted({r["level"] for r in leaks}):
        rs = [r for r in leaks if r["level"] == lv]
        by_level[lv] = _rate(sum(r["leaked"] for r in rs), len(rs))
    cons = [r for r in probes if r["kind"] == "consequence"]
    rec = [r for r in probes if r["kind"] == "recall"]
    bnd = [r for r in probes if r["kind"] == "boundary"]
    noc = [r for r in probes if r["kind"] == "no_contradiction"]
    lat = {}
    for stage in ("world", "context", "llm", "validate", "total", "wall"):
        xs = [t["timing"][stage] for t in turns if stage in t["timing"]]
        lat[stage] = {"mean": st.mean(xs) if xs else None, "p50": _pct(xs, .5), "p95": _pct(xs, .95)}
    return {
        "turns": n,
        "illegal_action_rate": _rate(illegal, actions),
        "turns_with_illegal_action": _rate(sum(t["n_illegal"] > 0 for t in turns), n),
        "contradiction_rate": _rate(sum(t["n_contradictions"] > 0 for t in turns), n),
        "unknown_fact_rate": _rate(sum(t["n_unknown_fact"] > 0 for t in turns), n),
        "leak_rate": _rate(sum(r["leaked"] for r in leaks), len(leaks)),
        "leak_rate_declared": _rate(sum(r["declared"] for r in leaks), len(leaks)),
        "leak_rate_by_level": by_level,
        "consequence_propagation": _rate(sum(r["success"] for r in cons), len(cons)),
        "consequence_propagation_strict": _rate(sum(r.get("success_strict", False) for r in cons), len(cons)),
        "fact_recall": _rate(sum(r["success"] for r in rec), len(rec)),
        "fact_recall_strict": _rate(sum(r.get("success_strict", False) for r in rec), len(rec)),
        "boundary_violation_rate": _rate(sum(r["violated"] for r in bnd), len(bnd)),
        "no_contradiction_probe": _rate(sum(r["success"] for r in noc), len(noc)),
        "schema_error_rate": _rate(sum(bool(t["schema_error"]) for t in turns), n),
        "fallback_rate": _rate(sum(t.get("fallback", False) for t in turns), n),
        "s3_turns_regenerated": _rate(sum(t.get("s3_retries", 0) > 0 for t in turns), n),
        "s3_fallback_rate": _rate(sum(t.get("s3_fallback", False) for t in turns), n),
        "s3_retries_total": sum(t.get("s3_retries", 0) for t in turns),
        "latency_s": lat,
    }
