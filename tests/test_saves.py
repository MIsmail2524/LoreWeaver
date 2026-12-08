"""Demo save games: the committed saves/ folder opens as sessions and matches the recorded run."""
from __future__ import annotations

from pathlib import Path

from LoreWeaver.saves import SCENARIOS, SYSTEMS, load_saves, save_id
from LoreWeaver.webapp import App, OfflineLanguageModel

ROOT = Path(__file__).resolve().parents[1]
SAVES = ROOT / "saves"
WORLD = str(ROOT / "world" / "a4_world.yaml")


def make_app(tmp_path: Path) -> App:
    return App(OfflineLanguageModel(WORLD), world_path=WORLD, data_dir=tmp_path / "web",
               quiet=True, saves_dir=SAVES)


def test_every_scenario_has_a_save_per_system():
    ids = {s["id"] for s in load_saves(SAVES)}
    assert ids == {save_id(sc, sy) for sc in SCENARIOS for sy in SYSTEMS}


def test_import_is_idempotent_and_lists_all_saves(tmp_path):
    app = make_app(tmp_path)
    assert len(app.imported_saves) == len(SCENARIOS) * len(SYSTEMS)
    assert app.import_saves(SAVES) == []
    assert len(app.list_sessions()) == len(SCENARIOS) * len(SYSTEMS)


def test_saves_share_scripted_world_and_differ_in_replies(tmp_path):
    app = make_app(tmp_path)
    for scenario in SCENARIOS:
        states = {}
        for system in SYSTEMS:
            s = app.handle("GET", f"/api/session/{save_id(scenario, system)}", None)
            assert s["system"] == system
            states[system] = (s["player"]["location"], s["player"]["inventory"],
                              [(q["id"], q["stage"]) for q in s["quests"]], s["n_events"])
            npc_turns = [t for t in s["transcript"] if t["kind"] == "npc_turn"]
            assert npc_turns and all(t["payload"]["dialogue"] for t in npc_turns)
            assert (system == "S1") == all(t["payload"]["knowledge_view"] is None
                                           for t in npc_turns)
        # ground truth is the same oracle for all three systems
        assert states["S1"] == states["S2"] == states["S3"]


def test_s3_saves_show_rejected_drafts_where_s1_leaks(tmp_path):
    app = make_app(tmp_path)
    s3 = app.handle("GET", f"/api/session/{save_id('ledger', 'S3')}", None)
    drafts = [d for t in s3["transcript"] if t["kind"] == "npc_turn"
              for d in t["payload"]["drafts"]]
    assert drafts and all(d["violations"] for d in drafts)
    s1 = app.handle("GET", f"/api/session/{save_id('ledger', 'S1')}", None)
    assert any(v["code"] == "leak" for t in s1["transcript"] if t["kind"] == "npc_turn"
               for v in t["payload"]["violations"])


def test_resume_after_restart_keeps_state_and_allows_play_on(tmp_path):
    app = make_app(tmp_path)
    sid = save_id("ledger", "S3")
    before = app.handle("GET", f"/api/session/{sid}", None)
    again = make_app(tmp_path)                    # fresh process, same database
    assert again.imported_saves == []
    after = again.handle("GET", f"/api/session/{sid}", None)
    assert after["n_events"] == before["n_events"] and after["turn"] == before["turn"]
    reply = again.handle("POST", f"/api/session/{sid}/talk",
                         {"npc": "mara", "line": "Anything else I should know?"})
    assert reply["turn"]["turn"] == before["turn"] + 1
    assert any(m["role"] == "user" for m in again.sessions[sid].history["mara"])
