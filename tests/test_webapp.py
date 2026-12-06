"""Web UI: game sessions, storage and the HTTP layer, all offline."""
from __future__ import annotations

import json
import sqlite3
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from LoreWeaver.eventlog import EventLog
from LoreWeaver.llm import CallRecord, DailyQuotaExceeded
from LoreWeaver.prompts import FALLBACK_LINE
from LoreWeaver.schemas import GiveItem, Proposal
from LoreWeaver.webapp import App, OfflineLanguageModel, make_server
from stub_language_model import StubLanguageModel

ROOT = Path(__file__).resolve().parents[1]
WORLD = str(ROOT / "world" / "a3_world.yaml")


class ScriptedModel:
    """Returns the given proposals in order; the last one repeats."""

    provider = "test"
    model = "scripted"
    temperature = 0.0
    reasoning_effort = None

    def __init__(self, *proposals: dict):
        self.proposals = list(proposals)
        self.messages: list[list[dict]] = []

    def propose(self, system, messages, npc, prompt_version):
        self.messages.append(list(messages))
        spec = self.proposals.pop(0) if len(self.proposals) > 1 else self.proposals[0]
        record = CallRecord(self.model, prompt_version, 0, 0.0, 0.01, 10, 5, "{}")
        return Proposal(npc=npc, **spec), record


class QuotaModel(ScriptedModel):
    def propose(self, system, messages, npc, prompt_version):
        raise DailyQuotaExceeded("Rate limit reached: tokens per day (TPD)")


def make_app(tmp_path: Path, llm) -> App:
    return App(llm, world_path=WORLD, data_dir=tmp_path / "web", quiet=True)


def events_of(session) -> list[str]:
    return [e.kind for e in EventLog(session.row["events_path"]).read()]


DACE_GIVES_COIN = {"dialogue": "A coin for luck.",
                   "actions": [GiveItem(giver="dace", receiver="player", item="silver_coin")]}
MARA_GIVES_LENS = {"dialogue": "Take the lens.",  # Mara does not hold the lens
                   "actions": [GiveItem(giver="mara", receiver="player", item="lantern_lens")]}


def test_new_session_state_comes_from_the_world(tmp_path: Path) -> None:
    state = make_app(tmp_path, StubLanguageModel()).new_session("S3").state()
    player = state["player"]
    assert player["location"]["id"] == "harbour"
    assert [n["id"] for n in player["npcs_here"]] == ["mara"]
    assert [i["id"] for i in player["items_here"]] == ["rope"]
    assert player["inventory"] == []
    assert {x["id"] for x in player["exits"]} == {"market", "chapel", "lighthouse"}
    assert {n["id"] for n in state["world"]["npcs"]} == {"mara", "oswin", "dace"}
    assert {q["id"]: q["stage"] for q in state["quests"]} == {"q1": "open", "q2": "locked",
                                                              "q3": "open"}
    assert state["events"] == [] and state["transcript"] == []


def test_unknown_system_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(Exception) as info:
        make_app(tmp_path, StubLanguageModel()).new_session("S9")
    assert getattr(info.value, "status", None) == 400


def test_legal_move_changes_location_through_the_engine(tmp_path: Path) -> None:
    session = make_app(tmp_path, StubLanguageModel()).new_session("S3")
    result = session.act({"type": "move", "to": "market"})
    assert result["ok"] and result["reasons"] == []
    assert session.state()["player"]["location"]["id"] == "market"
    assert events_of(session) == ["move"]


def test_illegal_actions_are_rejected_with_a_reason_and_change_nothing(tmp_path: Path) -> None:
    session = make_app(tmp_path, StubLanguageModel()).new_session("S3")
    before = session.state()
    for body in ({"type": "move", "to": "atlantis"},
                 {"type": "pick_up", "item": "sea_chart"},           # it lies in the chapel
                 {"type": "give_item", "item": "rope", "npc": "mara"},  # not held yet
                 {"type": "advance_quest", "quest": "q2"},           # q1 not done
                 {"type": "move", "to": "harbour"}):                 # already there
        result = session.act(body)
        assert not result["ok"] and result["reasons"], body
    after = session.state()
    assert after["player"] == before["player"] and after["quests"] == before["quests"]
    assert events_of(session) == []


def test_pick_up_and_quest_completion_fire_reactive_rules(tmp_path: Path) -> None:
    llm = ScriptedModel({"dialogue": "Here.",
                         "actions": [GiveItem(giver="dace", receiver="player",
                                              item="lantern_lens")]})
    session = make_app(tmp_path, llm).new_session("S3")
    assert session.act({"type": "pick_up", "item": "rope"})["ok"]
    session.act({"type": "move", "to": "market"})
    turn = session.talk("dace", "Could I have the lens?")
    assert [e["kind"] for e in turn["committed"]] == ["give_item", "change_trust"]
    assert session.act({"type": "advance_quest", "quest": "q1"})["ok"]   # -> lens_obtained
    done = session.act({"type": "advance_quest", "quest": "q1"})         # -> done
    assert done["ok"]
    kinds = [e["kind"] for e in done["events"]]
    assert kinds[0] == "advance_quest" and "change_trust" in kinds   # Mara trusts the player more
    state = session.state()
    assert {q["id"]: q["stage"] for q in state["quests"]}["q2"] == "open"   # unlocked by rule
    assert {i["id"] for i in state["player"]["inventory"]} == {"rope", "lantern_lens"}
    # The lighthouse picture follows the live status fact: dark before q1 is done, lit after.
    assert state["scenes"]["lighthouse"] == "lighthouse_lit"
    assert state["scene"] == "market"


def test_scene_keys_name_the_location_pictures(tmp_path: Path) -> None:
    state = make_app(tmp_path, ScriptedModel()).new_session("S3").state()
    assert state["scene"] == "harbour"
    assert state["scenes"] == {"harbour": "harbour", "market": "market", "chapel": "chapel",
                               "lighthouse": "lighthouse_dark"}


def test_s3_commits_a_valid_npc_action(tmp_path: Path) -> None:
    session = make_app(tmp_path, ScriptedModel(DACE_GIVES_COIN)).new_session("S3")
    session.act({"type": "move", "to": "market"})
    turn = session.talk("dace", "Got anything for me?")
    assert turn["violations"] == [] and not turn["fallback"]
    assert [e["kind"] for e in turn["committed"]] == ["give_item", "change_trust"]
    assert turn["knowledge_view"]["npc"] == "dace"
    assert set(turn["timing_s"]) >= {"context", "model", "validation", "commit", "total"}
    assert events_of(session) == ["move", "give_item", "change_trust"]
    assert [i["id"] for i in session.state()["player"]["inventory"]] == ["silver_coin"]


def test_s3_regenerates_an_illegal_action_then_falls_back_without_committing(tmp_path: Path) -> None:
    llm = ScriptedModel(MARA_GIVES_LENS)
    session = make_app(tmp_path, llm).new_session("S3")
    turn = session.talk("mara", "Give me the lens.")
    assert len(llm.messages) == 3                     # first proposal + 2 regenerations
    assert llm.messages[1][-1]["content"].startswith("[game engine]")
    assert len(turn["drafts"]) == 3 and turn["fallback"]
    assert turn["drafts"][0]["violations"][0]["code"] == "illegal_action"
    assert turn["dialogue"] == FALLBACK_LINE and turn["committed"] == []
    assert events_of(session) == []


def test_s3_regeneration_can_recover(tmp_path: Path) -> None:
    llm = ScriptedModel(MARA_GIVES_LENS, {"dialogue": "Ask Dace about lenses."})
    session = make_app(tmp_path, llm).new_session("S3")
    turn = session.talk("mara", "Give me the lens.")
    assert turn["regenerations"] == 1 and len(turn["drafts"]) == 1 and not turn["fallback"]
    assert turn["dialogue"] == "Ask Dace about lenses." and turn["violations"] == []


@pytest.mark.parametrize("system", ["S1", "S2"])
def test_s1_and_s2_never_commit_npc_actions(tmp_path: Path, system: str) -> None:
    session = make_app(tmp_path, ScriptedModel(DACE_GIVES_COIN)).new_session(system)
    session.act({"type": "move", "to": "market"})
    turn = session.talk("dace", "Got anything for me?")
    assert turn["proposed_actions"][0]["type"] == "give_item"
    assert turn["committed"] == [] and turn["commit_note"]
    assert turn["drafts"] == [] and turn["regenerations"] == 0
    assert (turn["knowledge_view"] is None) == (system == "S1")
    assert events_of(session) == ["move"]
    assert session.state()["player"]["inventory"] == []


def test_talking_needs_the_npc_to_be_present(tmp_path: Path) -> None:
    session = make_app(tmp_path, StubLanguageModel()).new_session("S3")
    with pytest.raises(Exception) as info:
        session.talk("dace", "hello")
    assert getattr(info.value, "status", None) == 400


def test_everything_is_stored_in_sqlite(tmp_path: Path) -> None:
    app = make_app(tmp_path, ScriptedModel(DACE_GIVES_COIN))
    session = app.new_session("S3")
    session.act({"type": "move", "to": "market"})
    session.talk("dace", "Hello")
    con = sqlite3.connect(app.store.path)
    sessions = con.execute("SELECT id, system, provider, model FROM sessions").fetchall()
    assert sessions == [(session.id, "S3", "test", "scripted")]
    turns = con.execute("SELECT turn, kind, payload FROM turns WHERE session_id = ? "
                        "ORDER BY id", (session.id,)).fetchall()
    assert [(t, k) for t, k, _ in turns] == [(1, "player_action"), (2, "npc_turn")]
    assert json.loads(turns[1][2])["dialogue"] == "A coin for luck."
    events = con.execute("SELECT seq, kind FROM events WHERE session_id = ? ORDER BY seq",
                         (session.id,)).fetchall()
    assert events == [(1, "move"), (2, "give_item"), (3, "change_trust")]
    con.close()


def test_session_resumes_after_restart_by_replaying_the_event_log(tmp_path: Path) -> None:
    first = make_app(tmp_path, ScriptedModel(DACE_GIVES_COIN))
    session = first.new_session("S3")
    session.act({"type": "move", "to": "market"})
    session.talk("dace", "Hello")
    before = session.state()

    llm = ScriptedModel({"dialogue": "Back again?"})
    restarted = make_app(tmp_path, llm)                      # fresh process, same storage
    assert [s["id"] for s in restarted.list_sessions()] == [session.id]
    resumed = restarted.get(session.id)
    after = resumed.state()
    assert after["player"] == before["player"] and after["world"] == before["world"]
    assert len(after["transcript"]) == 2
    turn = resumed.talk("dace", "Remember me?")
    assert turn["turn"] == 3
    assert [m["content"] for m in llm.messages[0]] == ["Hello", "A coin for luck.", "Remember me?"]
    assert [e.seq for e in EventLog(resumed.row["events_path"]).read()] == [1, 2, 3]


def test_offline_model_gives_on_request_and_stays_harmless(tmp_path: Path) -> None:
    session = make_app(tmp_path, OfflineLanguageModel(WORLD)).new_session("S3")
    plain = session.talk("mara", "What's the news?")
    assert plain["proposed_actions"] == [] and plain["claims"] == []
    asked = session.talk("mara", "Could you give me the ledger?")
    assert [e["kind"] for e in asked["committed"]] == ["give_item", "change_trust"]
    wrong = session.talk("mara", "Give me the lens, please")      # Mara has no lens
    assert wrong["regenerations"] == 1 and wrong["committed"] == [] and not wrong["fallback"]


# ---------- HTTP layer ----------

@pytest.fixture
def server(tmp_path: Path):
    app = make_app(tmp_path, OfflineLanguageModel(WORLD))
    httpd = make_server(app, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", app
    httpd.shutdown()
    httpd.server_close()


def call(url: str, method: str = "GET", body=None, raw: bytes | None = None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.headers.get("Content-Type"), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type"), error.read()


def test_http_serves_the_page_and_the_api(server) -> None:
    base, _ = server
    status, ctype, body = call(base + "/")
    assert status == 200 and ctype.startswith("text/html") and b"LoreWeaver" in body

    status, ctype, body = call(base + "/api/session", "POST", {"system": "S3"})
    assert status == 200 and ctype == "application/json"
    state = json.loads(body)
    sid = state["id"]
    assert state["player"]["location"]["id"] == "harbour"

    status, _, body = call(f"{base}/api/session/{sid}/action", "POST",
                           {"type": "move", "to": "market"})
    assert status == 200 and json.loads(body)["state"]["player"]["location"]["id"] == "market"

    status, _, body = call(f"{base}/api/session/{sid}/action", "POST",
                           {"type": "pick_up", "item": "sea_chart"})
    reply = json.loads(body)
    assert status == 200 and not reply["result"]["ok"] and reply["result"]["reasons"]

    status, _, body = call(f"{base}/api/session/{sid}/talk", "POST",
                           {"npc": "dace", "line": "Give me the coin"})
    reply = json.loads(body)
    assert status == 200 and reply["turn"]["committed"][0]["kind"] == "give_item"

    status, _, body = call(base + f"/api/session/{sid}")
    assert status == 200 and len(json.loads(body)["transcript"]) == 3
    status, _, body = call(base + "/api/sessions")
    assert status == 200 and json.loads(body)["sessions"][0]["id"] == sid
    status, _, body = call(base + "/api/info")
    assert status == 200 and json.loads(body)["offline"] is True


def test_http_bad_input_gives_clear_json_errors(server) -> None:
    base, _ = server
    sid = json.loads(call(base + "/api/session", "POST", {"system": "S2"})[2])["id"]
    cases = [
        (base + "/api/session", {"system": "S9"}, 400),
        (base + "/api/session", None, 400),                      # not JSON (raw below)
        (f"{base}/api/session/{sid}/action", {"type": "fly"}, 400),
        (f"{base}/api/session/{sid}/action", {"type": "move"}, 400),
        (f"{base}/api/session/{sid}/talk", {"npc": "mara"}, 400),
        (f"{base}/api/session/{sid}/talk", {"npc": "dace", "line": "hi"}, 400),  # not here
        (f"{base}/api/session/nope/talk", {"npc": "mara", "line": "hi"}, 404),
    ]
    for url, body, want in cases:
        raw = b"{not json" if body is None else None
        status, ctype, payload = call(url, "POST", body, raw=raw)
        assert status == want and ctype == "application/json", (url, body, status)
        assert json.loads(payload)["error"]
    assert call(base + "/api/nothing")[0] == 404
    assert call(base + "/")[0] == 200          # still serving after the errors


def test_http_daily_quota_gives_a_readable_error(tmp_path: Path) -> None:
    app = make_app(tmp_path, QuotaModel({"dialogue": "unused"}))
    httpd = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        sid = json.loads(call(base + "/api/session", "POST", {"system": "S3"})[2])["id"]
        status, _, body = call(f"{base}/api/session/{sid}/talk", "POST",
                               {"npc": "mara", "line": "hello"})
        assert status == 503 and "quota" in json.loads(body)["error"]
        state = json.loads(call(f"{base}/api/session/{sid}")[2])
        assert state["transcript"][-1]["kind"] == "npc_error"
        assert call(base + "/")[0] == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_http_serves_art_only_from_the_asset_folder(tmp_path: Path) -> None:
    art = tmp_path / "art"
    (art / "characters").mkdir(parents=True)
    (art / "characters" / "mara.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    (art / "notes.txt").write_text("not art")
    (tmp_path / "secret.svg").write_text("<svg/>")
    app = App(OfflineLanguageModel(WORLD), world_path=WORLD, data_dir=tmp_path / "web",
              quiet=True, asset_dir=art)
    httpd = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, ctype, body = call(base + "/assets/characters/mara.svg")
        assert status == 200 and ctype == "image/svg+xml" and body.startswith(b"<svg")
        assert json.loads(call(base + "/api/info")[2])["assets"] is True
        for path in ("/assets/notes.txt", "/assets/characters/nobody.svg",
                     "/assets/../secret.svg", "/assets/%2e%2e/secret.svg"):
            assert call(base + path)[0] == 404, path
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_without_an_asset_folder_the_page_is_text_only(tmp_path: Path) -> None:
    app = App(OfflineLanguageModel(WORLD), world_path=WORLD, data_dir=tmp_path / "web",
              quiet=True, asset_dir=None)
    assert app.info()["assets"] is False
    assert app.asset("characters/mara.svg") is None


def test_state_carries_the_world_graph_and_only_real_changes_move_nodes(tmp_path: Path) -> None:
    session = make_app(tmp_path, StubLanguageModel()).new_session("S3")
    before = session.state()["graph"]
    assert {n["type"] for n in before["nodes"]} == {"location", "npc", "player", "item", "quest", "fact"}
    assert next(e for e in before["edges"] if e["id"] == "rope|located_in|harbour")
    session.act({"type": "pick_up", "item": "rope"})
    after = session.state()["graph"]
    assert any(e["id"] == "player|holds|rope" for e in after["edges"])
    assert not any(e["id"] == "rope|located_in|harbour" for e in after["edges"])
    old = {n["id"]: (n["x"], n["y"]) for n in before["nodes"]}
    new = {n["id"]: (n["x"], n["y"]) for n in after["nodes"]}
    assert {i for i in old if old[i] != new[i]} == {"rope"}
