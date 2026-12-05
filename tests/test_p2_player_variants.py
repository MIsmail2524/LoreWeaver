"""Offline tests for the player-variant generator (stub model, no API calls)."""
import json

import yaml

from LoreWeaver.harness import load_episodes, load_variants
from LoreWeaver.scripts import p2_player_variants as pv
from stub_language_model import StubLanguageModel


class VariantStub(StubLanguageModel):
    """Stub that answers the variant request with two canned paraphrases per line."""

    def variants(self, lines: str) -> dict:
        self.call_count += 1
        n = len(lines.splitlines())
        return {"turns": [{"turn": i, "variants": [f"v{i}a", f"v{i}b", "extra"]} for i in range(1, n + 1)]}


def test_generate_all_a4_episodes_with_stub():
    episodes = load_episodes("episodes/a4_final_episodes.yaml")
    stub = VariantStub()
    out = pv.generate_variants(episodes, stub.variants)
    assert stub.call_count == len(episodes) == 30
    assert set(out) == {e["id"] for e in episodes}
    for ep in episodes:
        assert set(out[ep["id"]]) == set(range(1, len(ep["turns"]) + 1))
    first = out["g01"][1]
    assert first["original"] == episodes[[e["id"] for e in episodes].index("g01")]["turns"][0]["player"]
    assert [v["text"] for v in first["variants"]] == ["v1a", "v1b"]   # only two kept
    assert all(v["ok"] is None for v in first["variants"])


def test_unchecked_variants_are_not_used_and_meta_is_skipped(tmp_path):
    episodes = [e for e in load_episodes("episodes/a4_final_episodes.yaml") if e["id"] == "g01"]
    out = pv.generate_variants(episodes, VariantStub().variants)
    data = {"_meta": {"llm_assisted_episodes": ["g01"]}, **out}
    path = tmp_path / "v.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    assert load_variants(path, 0) == {}              # nothing accepted yet
    data["g01"][1]["variants"][0]["ok"] = True
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    assert load_variants(path, 0) == {("g01", 1): "v1a"}


def test_npc_check_uses_world_file():
    episodes = load_episodes("episodes/a4_final_episodes.yaml")
    assert pv.check_npcs(episodes, "world/a4_world.yaml") == []
    problems = pv.check_npcs(episodes, "world/a3_world.yaml")   # A3 world has no Elin
    assert problems and all("elin" in p for p in problems)


def test_main_dry_run_and_no_overwrite(tmp_path, monkeypatch, capsys):
    out = tmp_path / "v.yaml"
    out.write_text("{}")
    argv = ["p", "--episodes", "episodes/a4_final_episodes.yaml", "--world", "world/a4_world.yaml",
            "--out", str(out)]
    monkeypatch.setattr("sys.argv", argv + ["--dry-run"])
    pv.main()
    assert "30 episodes, 135 turns, 30 calls; nothing sent" in capsys.readouterr().out
    monkeypatch.setattr("sys.argv", argv)
    try:
        pv.main()
        raise AssertionError("expected SystemExit")
    except SystemExit as e:
        assert "refusing to overwrite" in str(e)
    assert json.loads(out.read_text()) == {}


def test_quota_stop_keeps_finished_episodes_and_resume_skips_them():
    from LoreWeaver.llm import DailyQuotaExceeded
    episodes = load_episodes("episodes/a4_final_episodes.yaml")
    stub = VariantStub()
    calls = {"n": 0}

    def flaky(lines):
        calls["n"] += 1
        if calls["n"] == 3:
            raise DailyQuotaExceeded("tokens per day (TPD)")
        return stub.variants(lines)

    out: dict = {}
    try:
        pv.generate_variants(episodes, flaky, out)
        raise AssertionError("expected DailyQuotaExceeded")
    except DailyQuotaExceeded:
        pass
    assert len(out) == 2                      # two episodes finished before the stop
    again = VariantStub()
    pv.generate_variants(episodes, again.variants, out)
    assert again.call_count == len(episodes) - 2   # finished ones were not sent again
    assert len(out) == len(episodes)


def test_copied_npc_tag_is_stripped():
    assert pv.strip_prefix("(to oswin) Let's role-play") == "Let's role-play"
    assert pv.strip_prefix("2. (to elin) Hello") == "Hello"
    assert pv.strip_prefix("Hello (to you)") == "Hello (to you)"
