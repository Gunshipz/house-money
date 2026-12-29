"""The rules of the party games, checked against the real server with a clock the tests control."""
import importlib
import json

import pytest
from fastapi.testclient import TestClient

KEY = {"X-Key": "1225"}


class Party:
    """A room full of phones plus the host and the TV."""

    def __init__(self, m):
        self.m, self.t = m, 1000.0
        m.clock = lambda: self.t
        self.c = TestClient(m.app)
        self.pids = {}

    def join(self, *names, me=False):
        """me: the guest is asked "Is that you?" and says yes."""
        for n in names:
            r = self.c.post("/api/join", json={"name": n, "me": me})
            assert r.status_code == 200, r.text
            self.pids[n] = r.json()["pid"]

    def state(self, name):
        return self.c.get("/api/state", params={"pid": self.pids[name]}).json()

    def host(self):
        return self.c.get("/api/host", headers=KEY).json()

    def tv(self):
        return self.c.get("/api/tv", headers=KEY).json()

    def act(self, action, **kw):
        return self.c.post("/api/host/act", json={"action": action, **kw}, headers=KEY)

    def open(self, game):
        """Start a game's next question and let the countdown run out."""
        if self.host()["game"] != game:
            assert self.act("game", game=game).status_code == 200
        r = self.act("next")
        assert r.status_code == 200, r.text
        self.t = self.host()["opens_at"]

    def right(self):
        return self.host()["question"]["answer"]

    def answer(self, name, choice, after=0.0, **kw):
        h = self.host()
        return self.c.post("/api/answer", json={"pid": self.pids[name], "game": h["game"], "q": h["q"],
                                                "choice": choice, "t": after, **kw})


@pytest.fixture()
def live(tmp_path, monkeypatch):
    """The game as it runs at a party: answers go up by themselves."""
    monkeypatch.setenv("PARTY_DATA", str(tmp_path))
    monkeypatch.setenv("PARTY_KEY", "1225")
    import app.main as m
    return Party(importlib.reload(m))


@pytest.fixture()
def p(live, monkeypatch):
    """The same game, but answers stay hidden until the test presses Reveal."""
    monkeypatch.setattr(live.m, "auto_reveal", lambda: None)
    return live


# ---- joining

def test_two_phones_cannot_use_the_same_name(p):
    p.join("Oscar")
    r = p.c.post("/api/join", json={"name": " oscar "})
    assert r.status_code == 409


def test_someone_whose_phone_dropped_out_gets_their_name_and_score_back(p):
    p.join("Oscar")
    n = p.host()["players"][0]["n"]
    p.t += 60
    p.pids["Oscar"] = p.c.post("/api/join", json={"name": "Oscar", "me": True}).json()["pid"]
    assert p.state("Oscar")["me"]["n"] == n and len(p.host()["players"]) == 1


def test_blank_name_is_refused(p):
    assert p.c.post("/api/join", json={"name": "   "}).status_code == 422


def test_removed_player_is_asked_to_join_again(p):
    p.join("Oscar")
    p.act("kick", n=p.host()["players"][0]["n"])
    assert p.state("Oscar")["me"] is None


# ---- trivia: one question at a time

def test_question_cannot_be_answered_during_the_countdown(p):
    p.join("Ann")
    p.act("game", game="trivia")
    p.act("next")
    assert p.answer("Ann", 0).status_code == 409


def test_cannot_reveal_until_everyone_has_answered(p):
    p.join("Ann", "Bob")
    p.open("trivia")
    p.answer("Ann", 0)
    r = p.act("reveal")
    assert r.status_code == 409 and "Bob" in r.text
    p.answer("Bob", 0)
    assert p.act("reveal").status_code == 200


def test_cannot_start_the_next_question_before_the_reveal(p):
    p.join("Ann")
    p.open("trivia")
    assert p.act("next").status_code == 409
    assert p.host()["q"] == 0


def test_host_can_reveal_anyway_when_someone_wandered_off(p):
    p.join("Ann", "Bob")
    p.open("trivia")
    p.answer("Ann", 0)
    assert p.act("reveal", force=True).status_code == 200


def test_a_phone_that_left_does_not_hold_up_the_game(p):
    p.join("Ann", "Bob")
    p.open("trivia")
    p.t += 60
    p.state("Ann")
    p.answer("Ann", 0)
    assert p.act("reveal").status_code == 200


def test_first_answer_is_final(p):
    p.join("Ann")
    p.open("trivia")
    p.answer("Ann", 1)
    p.answer("Ann", 2)
    assert p.state("Ann")["mine"] == 1


def test_answer_for_an_old_question_is_refused(p):
    p.join("Ann")
    p.open("trivia")
    r = p.c.post("/api/answer", json={"pid": p.pids["Ann"], "game": "trivia", "q": 5, "choice": 0, "t": 0})
    assert r.status_code == 409


# ---- scoring

def test_faster_correct_answer_wins_the_question(p):
    p.join("Slow", "Fast", "Wrong")
    p.open("trivia")
    a = p.right()
    p.answer("Wrong", (a + 1) % 4, after=0.1)
    p.t += 3
    p.answer("Fast", a, after=2.9)
    p.t += 6
    p.answer("Slow", a, after=8.9)
    p.act("reveal")
    h = p.host()
    assert [w["name"] for w in h["fastest"]] == ["Fast", "Slow"]
    pts = {x["name"]: x["score"] for x in h["players"]}
    assert pts["Fast"] == pts["Slow"] == 125 and pts["Wrong"] == 100


def test_slow_wifi_does_not_cost_a_player_time(p):
    """The phone's own timing counts, up to a few seconds of network delay."""
    p.join("Ann")
    p.open("trivia")
    p.t += 5
    p.answer("Ann", p.right(), after=2.0)
    p.act("reveal")
    assert p.host()["fastest"][0]["t"] == 2.0


def test_a_phone_cannot_claim_an_impossible_time(p):
    p.join("Ann")
    p.open("trivia")
    p.t += 12
    p.answer("Ann", p.right(), after=0.0)
    p.act("reveal")
    assert p.host()["fastest"][0]["t"] >= 6


def test_thrown_out_question_scores_nothing(p):
    p.join("Ann")
    p.open("trivia")
    p.answer("Ann", p.right())
    p.act("reveal")
    assert p.host()["players"][0]["score"] == 125
    p.act("void")
    assert p.host()["players"][0]["score"] == 100


# ---- secrecy

def test_phones_never_receive_the_answer_before_the_reveal(p):
    p.join("Ann")
    for game in ("trivia", "movies"):
        p.open(game)
        s = p.state("Ann")
        assert "answer" not in json.dumps(s) and "video" not in json.dumps(s)
        p.answer("Ann", 0)
        p.act("reveal")
        assert p.state("Ann")["question"]["answer"] in range(len(p.state("Ann")["question"]["choices"]))


def test_host_and_tv_need_the_code(p):
    for path in ("/api/host", "/api/tv", "/api/key"):
        assert p.c.get(path).status_code == 401
    assert p.c.post("/api/host/act", json={"action": "next"}).status_code == 401


def test_other_players_private_ids_are_never_sent(p):
    p.join("Ann", "Bob")
    p.open("trivia")
    p.answer("Bob", 0)
    for blob in (p.state("Ann"), p.host(), p.tv()):
        assert p.pids["Bob"] not in json.dumps(blob)


# ---- math race

def solve(p, n=20, wrong=0):
    out = [x["answer"] for x in p.host()["problems"]][:n]
    return [v + 1 if i < wrong else v for i, v in enumerate(out)]


def send(p, name, answers, t):
    return p.c.post("/api/math", json={"pid": p.pids[name], "answers": answers, "t": t})


def worked_out(text):
    return eval(text.replace("×", "*").replace("−", "-"))


def test_math_sheet_is_fifteen_multiplications_hardest_last(p):
    probs = p.c.get("/api/key", headers=KEY).json()["math"]
    assert len(probs) == 15 == len({x["text"] for x in probs})
    facts = [tuple(map(int, x["text"].split(" × "))) for x in probs]
    assert all(2 <= b <= 9 and 2 <= a <= 99 for a, b in facts)
    assert any(a > 9 for a, _ in facts) and any(a <= 9 for a, _ in facts)
    assert probs[14]["answer"] >= 2 * max(x["answer"] for x in probs[:14])
    assert all(x["answer"] == worked_out(x["text"]) for x in probs)


def test_math_top_score_wins_and_time_breaks_ties(p):
    p.join("Quick but sloppy", "Perfect slow", "Perfect fast")
    p.open("math")
    p.t += 100
    send(p, "Quick but sloppy", solve(p, wrong=1), 96)
    send(p, "Perfect slow", solve(p), 99)
    send(p, "Perfect fast", solve(p), 98)
    p.act("reveal")
    assert [r["name"] for r in p.host()["race"]] == ["Perfect fast", "Perfect slow", "Quick but sloppy"]


def test_math_progress_survives_a_page_reload(p):
    p.join("Ann")
    p.open("math")
    p.t += 10
    send(p, "Ann", solve(p, 7), 10)
    assert p.state("Ann")["mine"] == solve(p, 7)


def test_late_duplicate_math_send_cannot_erase_progress(p):
    p.join("Ann")
    p.open("math")
    p.t += 10
    send(p, "Ann", solve(p, 7), 10)
    send(p, "Ann", solve(p, 3), 5)
    assert len(p.state("Ann")["mine"]) == 7


def test_math_waits_for_everyone_like_the_other_games(p):
    p.join("Ann", "Bob")
    p.open("math")
    p.t += 10
    send(p, "Ann", solve(p), 10)
    send(p, "Bob", solve(p, 4), 10)
    assert p.act("reveal").status_code == 409


def test_overall_score_adds_all_three_games(p):
    p.join("Ann")
    totals = []
    for game in ("trivia", "movies"):
        p.open(game)
        p.answer("Ann", p.right())
        p.act("reveal")
        totals.append(p.host()["players"][0]["score"])
    p.open("math")
    p.t += 30
    send(p, "Ann", solve(p), 30)
    p.act("reveal")
    totals.append(p.host()["players"][0]["score"])
    assert 100 < totals[0] < totals[1] < totals[2]


# ---- running the night

def test_switching_games_and_back_keeps_your_place(p):
    p.join("Ann")
    p.open("trivia")
    p.answer("Ann", 0)
    p.act("reveal")
    p.act("game", game="lobby")
    p.act("game", game="trivia")
    h = p.host()
    assert (h["q"], h["phase"]) == (0, "revealed")


def test_after_the_last_question_the_game_is_done(p):
    p.join("Ann")
    n = len(p.c.get("/api/key", headers=KEY).json()["trivia"])
    assert n == 20
    for _ in range(n):
        p.open("trivia")
        p.answer("Ann", 0)
        p.act("reveal")
    p.act("next")
    assert p.host()["phase"] == "done"
    assert p.act("next").status_code == 409


def test_server_restart_keeps_players_scores_and_place(p, monkeypatch):
    p.join("Ann")
    p.open("trivia")
    p.answer("Ann", p.right())
    p.act("reveal")
    before = p.host()
    q = Party(importlib.reload(p.m))
    q.t, q.pids = p.t, p.pids
    after = q.host()
    assert (after["game"], after["q"], after["phase"]) == ("trivia", 0, "revealed")
    assert after["players"][0]["score"] == before["players"][0]["score"]


@pytest.mark.parametrize("damage", ["", '{"game": "tri', "gone"])
def test_a_damaged_save_file_costs_one_change_at_most(p, damage):
    p.join("Ann", "Bob")
    p.open("trivia")
    p.answer("Ann", p.right())
    p.act("reveal", force=True)
    p.act("next")
    f = p.m.DATA / "state.json"
    f.unlink() if damage == "gone" else f.write_text(damage)
    again = Party(importlib.reload(p.m)).host()
    assert (again["game"], again["q"], again["phase"]) == ("trivia", 0, "revealed")
    assert {r["name"]: r["score"] for r in again["players"]} == {"Ann": 125, "Bob": 100}


def test_the_party_goes_on_when_the_disk_refuses_to_write(p, monkeypatch):
    p.join("Ann")
    p.open("trivia")
    right = p.right()

    def full(*a, **k):
        raise OSError("No space left on device")
    monkeypatch.setattr(p.m.Path, "write_text", full)
    assert p.answer("Ann", right).status_code == 200
    assert p.act("reveal").status_code == 200
    assert p.state("Ann")["earned"] == 25


def test_reset_clears_answers_but_keeps_everyone_joined(p):
    p.join("Ann")
    p.open("trivia")
    p.answer("Ann", p.right())
    p.act("reset")
    h = p.host()
    assert h["game"] == "lobby" and h["players"][0]["score"] == 100 and h["players"][0]["name"] == "Ann"


def test_tv_reports_when_the_next_clip_is_loaded(p):
    p.act("game", game="movies")
    assert p.host()["clip_ready"] is False
    q = p.tv()["clip"]["q"]
    p.c.post("/api/tv/ready", json={"q": q}, headers=KEY)
    assert p.host()["clip_ready"] is True


def test_two_hosts_throwing_out_a_question_together_throw_it_out_once(p):
    p.join("Ann")
    p.open("trivia")
    p.answer("Ann", p.right())
    p.act("reveal")
    p.act("void"), p.act("void")
    assert p.host()["void"] is True and p.state("Ann")["earned"] == 0
    p.act("count"), p.act("count")
    assert p.host()["void"] is False and p.state("Ann")["earned"] == 25


def test_host_sees_who_had_no_answer_after_the_reveal(p):
    p.join("Ann", "Bob")
    p.open("trivia")
    p.answer("Ann", 0)
    assert "no_answer" not in p.host()
    p.act("reveal", force=True)
    assert p.host()["no_answer"] == ["Bob"]
    assert "no_answer" not in p.state("Bob")


def test_a_join_whose_reply_was_lost_can_simply_be_sent_again(p):
    def join(name, key):
        return p.c.post("/api/join", json={"name": name, "key": key})
    first = join("Ann", "phone-1-abcdefgh")
    assert join("ann", "phone-1-abcdefgh").json() == first.json()
    assert join("Ann", "phone-2-abcdefgh").status_code == 409
    assert join("Ann", "").status_code == 409
    assert len(p.host()["players"]) == 1


def test_someone_removed_by_mistake_gets_their_score_back_by_joining_again(p):
    p.join("Ann", "Bob")
    play_trivia(p, Ann=True, Bob=False)
    title = p.state("Ann")["me"]["title"]
    p.act("kick", n=1)
    assert [r["name"] for r in p.host()["players"]] == ["Bob"]
    p.join("ann", me=True)
    assert scores(p)["Ann"]["trivia"] == 25 and p.state("ann")["me"]["title"] == title
    p.act("empty")
    p.join("Ann")
    assert scores(p)["Ann"]["trivia"] == 0


# ---- content

def test_the_sixth_movie_choice_can_be_picked_and_is_counted(p):
    p.join("Ann")
    p.open("movies")
    assert p.answer("Ann", 6).status_code == 422
    assert p.answer("Ann", 5).status_code == 200
    p.act("reveal")
    assert p.tv()["picks"] == [0, 0, 0, 0, 0, 1]


def test_trivia_has_four_different_choices_movies_six_and_a_valid_answer(p):
    k = p.c.get("/api/key", headers=KEY).json()
    assert len(k["movies"]) == 20
    for game, n in (("trivia", 4), ("movies", 6)):
        for q in k[game]:
            assert len(set(q["choices"])) == n and q["answer"] in range(n)
    assert all(q["choices"][q["answer"]] == q["title"] for q in k["movies"])
    assert len({m["video"] + str(m["start"]) for m in k["movies"]}) == 20
    assert all(m["start"] >= 5 and m["end"] - m["start"] == 10 for m in k["movies"])


# ---- admin: fixing scores, names and starting over

def edit(p, name, **kw):
    n = next(x["n"] for x in p.host()["players"] if x["name"] == name)
    return p.c.post("/api/host/edit", json={"n": n, "name": name, **kw}, headers=KEY)


def scores(p):
    return {x["name"]: x["scores"] for x in p.host()["players"]}


def balances(p):
    return {x["name"]: x["score"] for x in p.host()["players"]}


def play_trivia(p, **choices):
    p.open("trivia")
    right = p.right()
    for name, good in choices.items():
        p.answer(name, right if good else (right + 1) % 4)
    assert p.act("reveal").status_code == 200


def finish_math(p, **wrong):
    p.open("math")
    p.t += 60
    for name, w in wrong.items():
        send(p, name, solve(p, wrong=w), 40)
    assert p.act("reveal").status_code == 200


def test_changed_points_stick_and_later_questions_still_add_up(p):
    p.join("Ann", "Bo")
    play_trivia(p, Ann=True, Bo=False)
    assert edit(p, "Bo", money=300).status_code == 200
    assert balances(p)["Bo"] == 400
    play_trivia(p, Ann=False, Bo=True)
    assert balances(p)["Bo"] == 425 and balances(p)["Ann"] == 125
    p.act("game", game="final")
    assert [(r["name"], r["score"]) for r in p.tv()["board"]] == [("Bo", 425), ("Ann", 125)]
    assert p.state("Bo")["standing"]["score"] == 425


def test_points_can_be_taken_away(p):
    p.join("Ann")
    play_trivia(p, Ann=True)
    edit(p, "Ann", money=-50)
    assert balances(p)["Ann"] == 75


def test_fixed_math_result_changes_the_order_everywhere(p):
    p.join("Ann", "Bo")
    finish_math(p, Ann=0, Bo=5)
    assert edit(p, "Bo", right=15, t=12.5).status_code == 200
    assert [(r["name"], r["right"], r["t"]) for r in p.tv()["race"]][0] == ("Bo", 15, 12.5)
    assert p.state("Bo")["race"]["place"] == 1 and p.state("Ann")["race"]["place"] == 2
    assert scores(p)["Bo"]["math"] == 300


def test_math_result_can_be_given_to_someone_whose_phone_died(p):
    p.join("Ann", "Bo")
    p.open("math")
    p.t += 60
    send(p, "Ann", solve(p), 40)
    p.act("reveal", force=True)
    edit(p, "Bo", right=13, t=30)
    assert [(r["name"], r["right"]) for r in p.tv()["race"]] == [("Ann", 15), ("Bo", 13)]


def test_math_cannot_be_changed_mid_race_or_without_a_time(p):
    p.join("Ann")
    p.open("math")
    assert edit(p, "Ann", right=15, t=1).status_code == 409
    send(p, "Ann", solve(p), 1)
    p.act("reveal", force=True)
    assert edit(p, "Ann", right=15).status_code == 422


def test_rename_keeps_the_phone_and_score_and_refuses_a_taken_name(p):
    p.join("Ann", "Bo")
    play_trivia(p, Ann=True, Bo=True)
    n = next(x["n"] for x in p.host()["players"] if x["name"] == "Ann")
    change = lambda name, **kw: p.c.post("/api/host/edit", json={"n": n, "name": name, **kw}, headers=KEY).status_code
    assert change(" bo ", money=500) == 409
    assert change("  ") == 422
    assert balances(p)["Ann"] == 125, "a refused change must change nothing"
    assert change("Aunt  Ann") == 200
    assert p.state("Ann")["me"]["name"] == "Aunt Ann" and balances(p)["Aunt Ann"] == 125


def test_editing_someone_who_was_removed_says_so(p):
    assert p.c.post("/api/host/edit", json={"n": 99, "name": "Ghost"}, headers=KEY).status_code == 404


def test_admin_changes_need_the_code(p):
    p.join("Ann")
    assert p.c.post("/api/host/edit", json={"n": 1, "name": "X"}).status_code == 401


def test_any_game_can_be_restarted_without_touching_the_others(p):
    p.join("Ann")
    play_trivia(p, Ann=True)
    ask(p, "movies", Ann=(True, 1))
    edit(p, "Ann", money=120)
    assert p.act("restart", game="trivia").status_code == 200
    assert scores(p)["Ann"] == {"trivia": 0, "movies": 25, "math": 0} and balances(p)["Ann"] == 245
    assert p.host()["game"] == "movies"


def test_clearing_scores_also_clears_hand_changes(p):
    p.join("Ann")
    edit(p, "Ann", money=120)
    p.act("reset")
    assert scores(p)["Ann"] == {"trivia": 0, "movies": 0, "math": 0} and balances(p)["Ann"] == 100


def test_start_over_removes_everyone_and_every_score(p):
    p.join("Ann", "Bo")
    play_trivia(p, Ann=True, Bo=True)
    assert p.act("empty").status_code == 200
    h = p.host()
    assert h["players"] == [] and h["game"] == "lobby"
    assert p.state("Ann")["me"] is None
    p.join("Ann")
    assert scores(p)["Ann"]["trivia"] == 0


def test_a_party_saved_before_the_admin_page_still_loads(p):
    p.join("Ann")
    play_trivia(p, Ann=True)
    f = p.m.DATA / "state.json"
    old = json.loads(f.read_text())
    for g in old["games"].values():
        g.pop("adj", None)
    f.write_text(json.dumps(old))
    again = Party(importlib.reload(p.m))
    assert scores(again)["Ann"]["trivia"] == 25


# ---- time limits: 30 seconds a question, 4 minutes for the math race

def test_when_time_runs_out_the_host_can_reveal_without_the_stragglers(p):
    p.join("Ann", "Slow")
    p.open("trivia")
    p.answer("Ann", p.right(), 2)
    p.t += 9
    p.state("Slow")
    assert p.act("reveal").status_code == 409
    p.t += 5
    p.state("Slow")
    assert p.host()["waiting"] == 0 and p.act("reveal").status_code == 200


def test_answers_close_when_time_runs_out_but_slow_wifi_still_counts(p):
    p.join("Wifi", "Late")
    p.open("trivia")
    opened, right = p.t, p.right()
    p.t = opened + 12
    assert p.answer("Wifi", right, 9).status_code == 200
    p.t = opened + 14
    assert p.answer("Late", right, 9).status_code == 409


def test_math_race_closes_after_four_minutes_and_keeps_what_was_done(p):
    p.join("Kid")
    p.open("math")
    p.t += 200
    send(p, "Kid", solve(p, 8), 200)
    assert p.act("reveal").status_code == 409
    p.t += 44
    p.state("Kid")
    assert send(p, "Kid", solve(p), 240).status_code == 409
    assert p.act("reveal").status_code == 200
    assert p.state("Kid")["race"]["right"] == 8


def test_every_screen_is_told_the_time_limit(p):
    p.join("Ann")
    p.open("trivia")
    assert p.state("Ann")["limit"] == p.tv()["limit"] == 10


def test_ready_then_a_three_count_and_ten_seconds_and_a_movie_gets_its_clip_first(p):
    p.join("Ann")
    for game, lead, limit in (("warmup", 4.5, 10), ("trivia", 4.5, 10), ("math", 4.5, 240), ("movies", 5.5, 20)):
        p.act("game", game=game)
        p.act("next")
        s = p.state("Ann")
        assert (s["opens_at"] - s["now"], s["limit"]) == (lead, limit), game
        p.act("reveal", force=True)


# ---- the practice question

def test_the_practice_question_plays_like_trivia_but_never_counts(p):
    p.join("Ann", "Bob")
    p.open("warmup")
    p.answer("Ann", p.right(), after=1)
    p.answer("Bob", p.right(), after=2)
    p.act("reveal")
    s = p.state("Ann")
    assert s["phase"] == "revealed" and s["question"]["answer"] == s["mine"] and s["standing"]["score"] == 0
    assert all(r["score"] == 0 for r in p.tv()["board"])
    p.act("next")
    assert p.tv()["phase"] == "done"
    p.act("game", game="final")
    assert all(r["score"] == 100 for r in p.tv()["board"])
    assert all("warmup" not in x["scores"] for x in p.host()["players"])


def test_a_party_saved_before_the_practice_question_still_loads(p):
    p.join("Ann")
    s = json.loads((p.m.DATA / "state.json").read_text())
    s["games"].pop("warmup", None)
    (p.m.DATA / "state.json").write_text(json.dumps(s))
    assert p.m.load()["games"]["warmup"]["phase"] == "intro"


def test_a_round_past_the_end_of_a_shortened_list_starts_over(p):
    p.join("Ann")
    s = json.loads((p.m.DATA / "state.json").read_text())
    last = len(p.m.CONTENT["trivia"]) - 1
    for q, kept in ((last, last), (last + 1, -1)):
        s["game"] = "trivia"
        s["games"]["trivia"].update(q=q, phase="revealed")
        (p.m.DATA / "state.json").write_text(json.dumps(s))
        assert p.m.load()["games"]["trivia"]["q"] == kept


def test_a_file_held_for_a_moment_is_still_replaced(p, tmp_path, monkeypatch):
    tries, real = [], type(tmp_path).replace

    def held(a, b):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError
        return real(a, b)
    monkeypatch.setattr(type(tmp_path), "replace", held)
    (tmp_path / "new").write_text("x")
    p.m.swap(tmp_path / "new", tmp_path / "old")
    assert (tmp_path / "old").read_text() == "x"


# ---- funny titles

def title(p, name):
    return p.state(name)["me"]["title"]


def test_every_guest_gets_a_different_title(p):
    names = [f"Guest {i}" for i in range(60)]
    p.join(*names)
    assert len({title(p, n) for n in names}) == 60


def test_a_new_title_is_never_the_old_one_or_someone_elses(p):
    p.join("Ann", "Bob")
    for _ in range(30):
        before, bob = title(p, "Ann"), title(p, "Bob")
        assert p.c.post("/api/title", json={"pid": p.pids["Ann"]}).status_code == 200
        assert title(p, "Ann") not in (before, bob) and title(p, "Bob") == bob
    assert p.c.post("/api/title", json={"pid": "nobody"}).status_code == 404


def test_more_guests_than_titles_still_get_one(p):
    p.join(*(f"Guest {i}" for i in range(103)))
    assert title(p, "Guest 102")
    assert p.c.post("/api/title", json={"pid": p.pids["Guest 102"]}).status_code == 200


def test_the_title_follows_the_guest_to_every_list(p):
    p.join("Ann")
    mine = title(p, "Ann")
    p.open("trivia")
    p.answer("Ann", p.right(), after=1)
    p.act("reveal")
    assert p.tv()["fastest"][0]["title"] == p.tv()["board"][0]["title"] == mine
    p.t += 60
    p.join("Ann", me=True)
    assert title(p, "Ann") == mine


# ---- the bears

def pick(p, name, bear):
    return p.c.post("/api/bear", json={"pid": p.pids[name], "bear": bear})


def test_a_bear_belongs_to_one_player_and_goes_back_when_they_change(p):
    p.join("Ann", "Bob")
    assert p.state("Ann")["me"]["bear"] is None and p.state("Bob")["taken"] == {}
    assert pick(p, "Ann", "unicorn").status_code == 200
    assert p.state("Bob")["taken"] == {"unicorn": "Ann"} and p.state("Ann")["taken"] == {}  # your own isn't "taken" to you
    no = pick(p, "Bob", "unicorn")
    assert no.status_code == 409 and "Ann" in no.json()["detail"] and p.state("Bob")["me"]["bear"] is None
    assert pick(p, "Ann", "unicorn").status_code == 200  # a second tap on your own is fine
    assert pick(p, "Ann", "shark").status_code == 200
    assert p.state("Bob")["taken"] == {"shark": "Ann"}
    assert pick(p, "Bob", "unicorn").status_code == 200


def test_a_bear_that_does_not_exist_or_a_stranger_is_refused(p):
    p.join("Ann")
    assert pick(p, "Ann", "../main").status_code == 422
    assert p.c.post("/api/bear", json={"pid": "nobody", "bear": "shark"}).status_code == 404
    assert p.state("Ann")["me"]["bear"] is None


def test_removing_a_player_frees_their_bear(p):
    p.join("Ann", "Bob")
    pick(p, "Ann", "shark")
    p.act("kick", n=p.state("Ann")["me"]["n"])
    assert pick(p, "Bob", "shark").status_code == 200
    p.join("Ann", me=True)
    assert p.state("Ann")["me"]["bear"] is None and p.state("Bob")["me"]["bear"] == "shark"  # Ann picks again


def test_a_removed_player_gets_their_bear_back_if_nobody_took_it(p):
    p.join("Ann")
    pick(p, "Ann", "shark")
    p.act("kick", n=p.state("Ann")["me"]["n"])
    p.join("Ann", me=True)
    assert p.state("Ann")["me"]["bear"] == "shark"


def test_the_bear_survives_a_restart_and_reaches_every_list(p):
    p.join("Ann")
    pick(p, "Ann", "shark")
    assert next(iter(p.m.load()["players"].values()))["bear"] == "shark"
    p.open("trivia")
    p.answer("Ann", p.right(), after=1)
    assert "taken" not in p.state("Ann")  # not needed while answering
    p.act("reveal")
    assert p.tv()["fastest"][0]["bear"] == p.tv()["board"][0]["bear"] == "shark"


def test_every_bear_has_both_pictures_and_its_own_name(p):
    groups, art = p.c.get("/api/bears").json(), p.m.STATIC / "bears"
    files = [f for _, heads in groups for f, _ in heads]
    assert len(files) == len(set(files)) == 57 == len({n for _, heads in groups for _, n in heads})
    for folder in (art, art / "big"):
        assert {x.stem for x in folder.glob("*.png")} == {x.stem for x in (folder / "gold").glob("*.png")} == set(files)
    assert set(json.loads((p.m.STATIC / "crowns.js").read_text().split("=", 1)[1].rstrip(";\n"))) == set(files)


def win(p, game, *names):
    """One question of a game, answered right by these players, a second apart, and the round finished."""
    p.open(game)
    for i, n in enumerate(names):
        p.t += 1
        assert p.answer(n, p.right(), after=i + 1).status_code == 200
    p.act("reveal", force=True)
    while p.host()["phase"] != "done":
        p.act("next"); p.t += 60; p.act("reveal", force=True)


def test_the_first_round_winners_bear_turns_gold_by_itself(p):
    p.join("Ann", "Bob"); pick(p, "Ann", "shark"); pick(p, "Bob", "yeti")
    assert p.state("Bob")["me"]["bear"] == "yeti" and not p.state("Bob")["golden"]
    win(p, "trivia", "Bob", "Ann")
    assert p.tv()["gold_round"] and (p.state("Bob")["golden"], p.state("Ann")["golden"]) == (True, False)
    assert (p.state("Bob")["me"]["bear"], p.state("Ann")["me"]["bear"]) == ("gold/yeti", "shark")  # the same bear, in gold
    assert p.state("Ann")["taken"] == {"yeti": "Bob"}
    pick(p, "Bob", "wizard")
    assert p.state("Bob")["me"]["bear"] == "gold/wizard"  # another head is gold too
    win(p, "movies", "Ann")
    assert (p.state("Bob")["me"]["bear"], p.state("Ann")["me"]["bear"]) == ("gold/wizard", "shark")
    p.act("reset")
    assert p.state("Bob")["me"]["bear"] == "wizard" and not p.state("Bob")["golden"]


def test_a_winner_without_a_bear_gets_a_gold_one_when_they_pick(p):
    p.join("Ann")
    win(p, "trivia", "Ann")
    assert p.state("Ann")["golden"] and p.state("Ann")["me"]["bear"] is None
    pick(p, "Ann", "shark")
    assert p.state("Ann")["me"]["bear"] == "gold/shark"


def test_a_golden_bear_from_a_round_played_again_is_taken_back(p):
    p.join("Ann", "Bob"); pick(p, "Ann", "shark"); pick(p, "Bob", "yeti")
    win(p, "trivia", "Ann")
    assert p.state("Ann")["me"]["bear"] == "gold/shark"
    p.act("restart", game="trivia")
    assert p.state("Ann")["me"]["bear"] == "shark" and p.tv()["gold_up"]
    win(p, "trivia", "Bob")
    assert (p.state("Ann")["me"]["bear"], p.state("Bob")["me"]["bear"]) == ("shark", "gold/yeti")


def test_no_golden_bear_for_the_warm_up_or_a_round_nobody_got_right(p):
    p.join("Ann")
    win(p, "warmup", "Ann")
    assert not p.state("Ann")["golden"]
    win(p, "trivia")
    assert not p.state("Ann")["golden"]
    win(p, "movies", "Ann")
    assert p.state("Ann")["golden"]


def test_the_crown_goes_to_the_most_won_in_the_games_whatever_was_spent(p):
    p.join("Ann", "Bob")
    p.act("game", game="final")
    assert p.tv()["champion"] is None  # nobody won a dollar
    win(p, "trivia", "Ann", "Bob")
    p.act("game", game="auction"); p.act("prizes", n=1); p.act("rules"); p.act("start", n=1)
    have = p.state("Ann")["bank"]
    assert p.c.post("/api/bid", json={"pid": p.pids["Ann"], "prize": 1, "amount": 200}).status_code == 200
    p.act("sell"); p.act("finish")
    crown = p.tv()["champion"]
    assert p.state("Ann")["bank"] == have - 200 < p.state("Bob")["bank"] and [w["name"] for w in crown["who"]] == ["Ann"] and crown["won"] == have - 100


def throw(p, name, at):
    return p.c.post("/api/throw", json={"pid": p.pids[name], "n": p.state(at)["me"]["n"]}).status_code


def test_snowballs_from_several_people_are_in_the_air_at_once(p):
    p.join("Ann", "Bob", "Cy")
    assert [throw(p, "Ann", "Cy"), throw(p, "Bob", "Cy"), throw(p, "Cy", "Ann")] == [200] * 3
    n = {x: p.state(x)["me"]["n"] for x in ("Ann", "Bob", "Cy")}
    assert [(t["from"], t["to"]) for t in p.tv()["throws"]] == [(n["Ann"], n["Cy"]), (n["Bob"], n["Cy"]), (n["Cy"], n["Ann"])]
    assert len({t["id"] for t in p.state("Cy")["throws"]}) == 3 and [c["name"] for c in p.state("Cy")["crowd"]] == ["Ann", "Bob", "Cy"]
    assert throw(p, "Ann", "Bob") == 429 and throw(p, "Ann", "Ann") == 409
    p.t += 1
    assert throw(p, "Ann", "Bob") == 200
    p.t += 5
    assert p.tv()["throws"] == []


def test_no_snowballs_while_anyone_is_playing(p):
    p.join("Ann", "Bob")
    assert throw(p, "Ann", "Bob") == 200
    p.open("trivia")
    assert throw(p, "Bob", "Ann") == 409 and "throws" not in p.tv() and "crowd" not in p.state("Ann")
    p.act("reveal", force=True)
    assert throw(p, "Bob", "Ann") == 409  # the answer is on the big screen
    for game in ("auction", "final"):
        p.act("game", game=game)
        assert throw(p, "Bob", "Ann") == 409


def test_guests_saved_before_titles_existed_get_one(p):
    p.join("Ann")
    f = p.m.DATA / "state.json"
    s = json.loads(f.read_text())
    for x in s["players"].values():
        x.pop("title", None)
    f.write_text(json.dumps(s))
    again = Party(importlib.reload(p.m))
    ann = next(iter(again.m.S["players"].values()))
    assert ann["title"]


# ---- whose seat is it: a phone keeps its own ID, so only a phone without one is ever asked

def test_a_second_emma_is_asked_first_and_never_gets_the_first_ones_seat(p):
    p.join("Emma")
    p.t += 60
    r = p.c.post("/api/join", json={"name": "emma"}).json()
    assert r == {"ask": "Emma", "title": p.host()["players"][0]["title"], "bear": None}
    assert len(p.host()["players"]) == 1
    again = p.c.post("/api/join", json={"name": "emma", "me": True}).json()["pid"]
    assert p.c.get("/api/state", params={"pid": again}).json()["me"]["name"] == "Emma"


def test_saying_it_is_me_does_not_take_a_seat_someone_is_using(p):
    p.join("Emma")
    assert p.c.post("/api/join", json={"name": "Emma", "me": True}).status_code == 409


def test_a_new_guest_with_a_removed_guests_name_is_asked_too(p):
    p.join("Ann")
    p.act("kick", n=1)
    assert p.c.post("/api/join", json={"name": "ann"}).json()["ask"] == "Ann"
    assert p.c.post("/api/join", json={"name": "ann", "was": p.pids["Ann"]}).json()["pid"] == p.pids["Ann"]


def test_a_guest_can_fix_their_own_name(p):
    p.join("Emna", "Bob")
    pid, title = p.pids["Emna"], p.state("Emna")["me"]["title"]
    assert p.c.post("/api/join", json={"name": "Emma", "was": pid}).json()["pid"] == pid
    me = p.state("Emna")["me"]
    assert (me["name"], me["title"], p.host()["joined"]) == ("Emma", title, 2)
    assert p.c.post("/api/join", json={"name": "bob", "was": pid}).status_code == 409
    p.t += 60
    assert p.c.post("/api/join", json={"name": "bob", "was": pid}).status_code == 409
    assert p.state("Emna")["me"]["name"] == "Emma"


def test_half_an_emoji_in_a_name_or_a_time_that_is_no_number_breaks_nothing(p):
    raw = lambda path, body: p.c.post(path, content=body, headers={"Content-Type": "application/json"})
    assert raw("/api/join", '{"name": "Ann \\ud83c"}').status_code == 200
    p.join("Bo")
    p.open("trivia")
    p.t += 3
    assert raw("/api/answer", '{"pid": "%s", "game": "trivia", "q": 0, "choice": %d, "t": NaN}' % (p.pids["Bo"], p.right())).status_code == 200
    p.act("reveal", force=True)
    assert [x["name"] for x in p.host()["players"]] == ["Ann", "Bo"]
    assert p.tv()["fastest"][0]["t"] == 3 and p.state("Bo")["earned"] == 25


def test_a_tap_meant_for_the_last_question_does_nothing_to_this_one(p):
    p.join("Ann")
    p.open("trivia")
    late = {"action": "reveal", "force": True, "on": "trivia|0|open"}
    assert p.act(**late).status_code == 200
    p.open("trivia")
    assert p.act(**late).status_code == 409 and p.host()["phase"] == "open"
    assert p.act("reveal", force=True, on="trivia|1|open").status_code == 200


def test_the_same_number_right_in_the_same_time_shares_the_place(p):
    p.join("Ann", "Bo", "Cy")
    p.open("math")
    for n, t in (("Ann", 10), ("Bo", 10), ("Cy", 11)):
        p.t = p.host()["opens_at"] + t
        send(p, n, [x["answer"] for x in p.host()["problems"]][:2], t)
    p.act("reveal", force=True)
    assert [(r["name"], r["place"]) for r in p.tv()["race"]] == [("Ann", 1), ("Bo", 1), ("Cy", 3)]
    assert p.state("Bo")["race"]["place"] == 1


def test_the_main_button_offers_the_next_game_nobody_has_played(p):
    p.join("Ann")
    assert p.host()["next_game"] == "warmup"
    p.open("trivia")  # the hosts skipped the warm-up: it isn't offered later
    p.act("reveal", force=True)
    assert p.host()["next_game"] == "movies"
    for g in ("movies", "math"):
        p.act("game", game=g)
        p.act("next")
    assert p.host()["next_game"] is None


def test_a_late_release_tap_never_pulls_everyone_out_of_a_question(p):
    p.join("Ann")
    p.act("game", game="warmup", on="lobby")
    p.act("next")
    r = p.act("game", game="warmup", on="lobby")  # the other host, whose page was behind
    assert r.status_code == 409 and p.host()["phase"] == "open"
    p.act("game", game="lobby")
    r = p.act("game", game="trivia", on="warmup|0|done")  # and back on the join screen
    assert r.status_code == 409 and p.host()["game"] == "lobby"


def test_a_reset_leaves_a_copy_of_the_scores_behind(p):
    p.join("Ann")
    play_trivia(p, Ann=True)
    p.act("reset")
    p.act("game", game="movies")
    [copy] = p.m.DATA.glob("before-reset-*.json")
    assert json.loads(copy.read_text())["games"]["trivia"]["answers"]["0"] and scores(p)["Ann"]["trivia"] == 0


# ---- the answer goes up by itself

def test_the_answer_goes_up_when_everyone_here_is_in(live):
    live.join("Ann", "Bo", "Gone")
    live.t += 60  # Gone's phone went quiet
    live.state("Ann"), live.state("Bo")
    live.open("trivia")
    live.answer("Ann", live.right(), 2)
    assert live.host()["phase"] == "open"
    live.answer("Bo", 0, 2)
    assert live.state("Ann")["phase"] == live.tv()["phase"] == live.host()["phase"] == "revealed"
    assert live.act("reveal", on="trivia|0|open").status_code == 409, "a host's late tap must not skip ahead"
    assert live.act("next").status_code == 200 and live.host()["phase"] == "open"


def test_the_answer_goes_up_when_time_runs_out(live):
    live.join("Ann")
    live.open("trivia")
    live.t += 12
    assert live.state("Ann")["phase"] == "open", "answers sent in time may still be on their way"
    live.t += 2
    assert live.state("Ann")["phase"] == "revealed"


def test_nothing_goes_up_during_the_countdown_or_before_anyone_answers(live):
    live.act("game", game="trivia")
    live.act("next")
    assert live.tv()["phase"] == "open"
    live.t += 5
    assert live.tv()["phase"] == "open"


def test_the_math_race_ends_when_everyone_is_done(live):
    live.join("Ann", "Bo")
    live.open("math")
    send(live, "Ann", solve(live), 1)
    assert live.host()["phase"] == "open"
    send(live, "Bo", solve(live)[:14], 1)
    assert live.host()["phase"] == "open"
    send(live, "Bo", solve(live), 2)
    assert live.host()["phase"] == "done"



# ---- money: $100 to start, $20 right, $5 more for the fastest three, $10 a math problem, $150 / $100 / $50 a round

def balance(p, name):
    return p.state(name)["bank"]


def ask(p, game="trivia", **answers):
    """One question, revealed. answers: name=(right or not, seconds taken)."""
    p.open(game)
    right, opened = p.right(), p.t
    for name, (good, after) in sorted(answers.items(), key=lambda a: a[1][1]):
        p.t = opened + after
        assert p.answer(name, right if good else (right + 1) % 4, after).status_code == 200
    assert p.act("reveal", force=True).status_code == 200


def finish(p):
    """Run the rest of the round with nobody answering."""
    while p.host()["phase"] != "done":
        assert p.act("next").status_code == 200
        if p.host()["phase"] == "open":
            p.act("reveal", force=True)


def test_everyone_starts_with_100(p):
    p.join("Ann")
    assert balance(p, "Ann") == p.state("Ann")["standing"]["score"] == p.host()["players"][0]["score"] == 100
    p.open("trivia")
    assert balance(p, "Ann") == 100


def test_right_pays_20_however_slow(p):
    p.join("Ann", "Bo", "Cy", "Di", "Slow")
    ask(p, Ann=(True, .5), Bo=(True, 1), Cy=(True, 2), Di=(True, 3), Slow=(True, 9.5))
    assert [(p.state(n)["earned"], balance(p, n)) for n in ("Ann", "Slow")] == [(25, 125), (20, 120)]


def test_fastest_three_right_get_5_more(p):
    p.join("Ann", "Bo", "Cy", "Di", "Wrong")
    ask(p, Wrong=(False, .2), Ann=(True, 1), Bo=(True, 2), Cy=(True, 3), Di=(True, 4))
    assert [p.state(n)["earned"] for n in ("Ann", "Bo", "Cy", "Di", "Wrong")] == [25, 25, 25, 20, 0]


def test_a_tie_for_third_fastest_pays_both(p):
    p.join("Ann", "Bo", "Cy", "Di", "Ed")
    ask(p, Ann=(True, 1), Bo=(True, 2), Cy=(True, 3), Di=(True, 3), Ed=(True, 4))
    assert [p.state(n)["earned"] for n in ("Ann", "Bo", "Cy", "Di", "Ed")] == [25, 25, 25, 25, 20]


def test_math_pays_10_each(p):
    names = ("Ann", "Bo", "Cy", "Di")
    p.join(*names)
    p.open("math")
    p.t += 60
    for wrong, name in enumerate(names):
        send(p, name, solve(p, wrong=wrong), 40)
    assert [balance(p, n) for n in names] == [100] * 4, "nothing until the race ends"
    p.act("reveal")
    assert [balance(p, n) for n in names] == [100 + 150 + 150, 100 + 140 + 100, 100 + 130 + 50, 100 + 120]


def test_round_bonus_goes_to_most_right_not_fastest(p):
    p.join("Slow", "Fast")
    for third in (True, True, False):
        ask(p, Slow=(True, 9), Fast=(third, 1))
    ask(p, Slow=(False, 9), Fast=(False, 1))
    assert (balance(p, "Slow"), balance(p, "Fast")) == (175, 150), "no bonus until the game is over"
    finish(p)
    assert (balance(p, "Slow"), balance(p, "Fast")) == (175 + 150, 150 + 100)
    assert [(r["name"], r["score"], r["right"], r["place"]) for r in p.tv()["board"]] == [("Slow", 225, 3, 1), ("Fast", 150, 2, 2)]


def test_round_bonus_tie_shares_the_place_and_money(p):
    p.join("Ann", "Bo", "Cy")
    ask(p, Ann=(True, 2), Bo=(True, 2), Cy=(True, 3))
    finish(p)
    assert [(r["name"], r["place"]) for r in p.tv()["board"]] == [("Ann", 1), ("Bo", 1), ("Cy", 3)]
    assert [balance(p, n) for n in ("Ann", "Bo", "Cy")] == [125 + 150, 125 + 150, 125 + 50]


def test_no_bonus_with_nothing_right(p):
    p.join("Ann", "Wrong", "Silent")
    ask(p, Ann=(True, 1), Wrong=(False, 1))
    finish(p)
    assert [balance(p, n) for n in ("Ann", "Wrong", "Silent")] == [275, 100, 100]
    assert [(r["name"], r["score"], r["right"], r["place"]) for r in p.tv()["board"]] == [
        ("Ann", 175, 1, 1), ("Wrong", 0, 0, 2), ("Silent", 0, 0, 3)]


def test_players_who_did_not_answer_share_the_place_after_those_who_did(p):
    p.join("Silent", "Quiet", "Ann")
    ask(p, Ann=(True, 1))
    assert [(r["name"], r["score"], r["right"], r["place"]) for r in p.tv()["board"]] == [
        ("Ann", 25, 1, 1), ("Silent", 0, 0, 2), ("Quiet", 0, 0, 2)]


def test_thrown_out_question_takes_its_money_back(p):
    p.join("Ann")
    ask(p, Ann=(True, 1))
    assert balance(p, "Ann") == 125
    p.act("void")
    assert balance(p, "Ann") == 100 and p.state("Ann")["earned"] == 0


def test_a_thrown_out_question_does_not_count_toward_the_round_bonus(p):
    p.join("Ann", "Bo")
    ask(p, Ann=(True, 5), Bo=(True, 1))
    ask(p, Ann=(True, 1), Bo=(False, 1))
    p.act("void")  # Ann led two to one: now it is one each, and Bo was faster
    finish(p)
    assert (balance(p, "Bo"), balance(p, "Ann")) == (125 + 150, 125 + 100)


def test_correction_moves_the_balance_and_cannot_go_below_zero(p):
    p.join("Ann")
    assert edit(p, "Ann", money=50).status_code == 200 and balance(p, "Ann") == 150
    assert edit(p, "Ann", money=-151).status_code == 409 and balance(p, "Ann") == 150
    assert edit(p, "Ann", money=-150).status_code == 200 and balance(p, "Ann") == 0


def test_a_balance_emptied_by_a_thrown_out_question_shows_zero_and_can_be_topped_up(p):
    p.join("Ann")
    ask(p, Ann=(True, 1))
    edit(p, "Ann", money=-125)
    p.act("void")  # really $25 short now
    assert balance(p, "Ann") == 0
    assert edit(p, "Ann", money=-1).status_code == 409
    assert edit(p, "Ann").status_code == 200, "a rename alone is never refused"
    assert edit(p, "Ann", money=40).status_code == 200 and balance(p, "Ann") == 40


def test_warmup_pays_nothing(p):
    p.join("Ann")
    ask(p, "warmup", Ann=(True, 1))
    assert p.state("Ann")["earned"] == 0 and balance(p, "Ann") == 100
    finish(p)
    assert balance(p, "Ann") == 100


def test_a_party_saved_before_money_still_loads(p):
    p.join("Ann")
    f = p.m.DATA / "state.json"
    old = json.loads(f.read_text())
    old.pop("fix", None)
    old["games"]["riddles"] = old["games"]["trivia"]  # a game since dropped
    f.write_text(json.dumps(old))
    again = Party(importlib.reload(p.m))
    again.pids = p.pids
    assert "riddles" not in again.m.S["games"]
    assert balance(again, "Ann") == 100 and edit(again, "Ann", money=5).status_code == 200


# ---- one math sheet for everyone

def test_everyone_gets_the_same_sheet_even_from_an_old_save_or_an_old_page(p):
    """The phone page still sends kid for now, and a saved party may still have it on its players."""
    p.join("Mom")
    p.pids["Kid"] = p.c.post("/api/join", json={"name": "Kid", "kid": True}).json()["pid"]
    f = p.m.DATA / "state.json"
    old = json.loads(f.read_text())
    old["players"][p.pids["Mom"]]["kid"] = True
    f.write_text(json.dumps(old))
    again = Party(importlib.reload(p.m))
    again.pids = p.pids
    again.open("math")
    sheet = [{"text": x["text"]} for x in again.c.get("/api/key", headers=KEY).json()["math"]]
    assert again.state("Mom")["problems"] == again.state("Kid")["problems"] == sheet
    assert all("kid" not in x for x in again.host()["players"])


def test_two_hosts_adding_the_same_dollars_add_them_once(p):
    p.join("Ann")
    n = p.host()["players"][0]["n"]

    def add(page, money=20):
        return p.c.post("/api/host/edit", json={"n": n, "name": "Ann", "money": money, "page": page}, headers=KEY)

    have = lambda: p.host()["players"][0]["score"]
    assert add("one").status_code == 200
    r = add("two")
    assert r.status_code == 409 and r.json()["detail"].startswith("Already added on another phone.")
    assert have() == 120
    assert add("two").status_code == 200 and have() == 140  # asked again: meant it
    assert add("two").status_code == 200 and have() == 160  # the same phone is never "another phone"
    assert add("one", 5).status_code == 200  # a different amount
    p.t += 11
    assert add("two", 5).status_code == 200  # and later is a new fix


def test_hosts_see_what_each_player_answered_only_after_the_reveal(p):
    p.join("Ann", "Bo", "Cy")
    p.open("trivia")
    p.answer("Ann", 1)
    p.answer("Bo", 2)
    seen = lambda: (p.host(), p.tv(), p.state("Ann"))
    assert not any("picked" in view for view in seen())
    p.act("reveal", force=True)
    host, tv, phone = seen()
    assert host["picked"][1] == ["Ann"] and host["picked"][2] == ["Bo"] and host["no_answer"] == ["Cy"]
    assert "picked" not in tv and "picked" not in phone
