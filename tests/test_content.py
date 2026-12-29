"""The settings and questions loader (app/content.py), the questions that ship with the game, the math sheet and the titles."""
import re
import runpy
import tomllib
from pathlib import Path

import pytest

from app.content import CONTENT
from app.titles import TITLES

ROOT = Path(__file__).resolve().parent.parent
FILES = Path(__file__).parent / "files"


def load(monkeypatch, folder):
    """A fresh run of the loader on one folder. app.content, which the other tests use, is left alone."""
    monkeypatch.setenv("PARTY_FILES", str(folder))
    return runpy.run_path(str(ROOT / "app" / "content.py"))


def changed(tmp_path, name, old, new):
    """A copy of the tests' files with one thing changed in one of them."""
    for f in ("party.toml", "questions.toml"):
        text = (FILES / f).read_text("utf-8")
        if f == name:
            assert old in text, old
            text = text.replace(old, new, 1)
        (tmp_path / f).write_text(text, "utf-8")
    return tmp_path


def test_a_good_file_is_accepted(monkeypatch):
    got = load(monkeypatch, FILES)
    c = got["CONTENT"]
    assert (got["NAME"], got["ADDRESS"], got["MINUTES"]) == ("The Moose Pond Bash", "https://party.example.com", 85)
    assert [len(c[g]) for g in ("warmup", "trivia", "movies")] == [1, 20, 20]
    written = tomllib.loads((FILES / "questions.toml").read_text("utf-8"))
    for game, n, key in (("trivia", 4, "right"), ("movies", 6, "title")):
        for q, w in zip(c[game], written[game]):
            assert len(set(q["choices"])) == n == len(q["choices"]) and q["choices"][q["answer"]] == w[key]
    assert all(m["end"] - m["start"] == 10 for m in c["movies"])
    assert load(monkeypatch, FILES)["CONTENT"] == c, "choices are shuffled the same way every start"


def test_an_address_without_https_gets_it(tmp_path, monkeypatch):
    folder = changed(tmp_path, "party.toml", "https://party.example.com", "party.example.com/")
    assert load(monkeypatch, folder)["ADDRESS"] == "https://party.example.com"


@pytest.mark.parametrize("name, old, new, says", [
    ("party.toml", 'name = "The Moose Pond Bash"', 'name = ""', "party.toml needs name"),
    ("party.toml", "minutes = 85", 'minutes = "85"', "party.toml needs minutes = a number"),
    ("party.toml", "minutes = 85", "minutes = ", "party.toml can't be read"),
    ("questions.toml", "[warmup]", "[practice]", "needs a [warmup]"),
    ("questions.toml", '"How many days are in a week?"', '""', "[warmup] needs question"),
    ("questions.toml", 'right = "Gooseberry"', "", "[[trivia]] number 1 needs right"),
    ("questions.toml", '"Kumquat", ', "", "[[trivia]] number 1 needs wrong = [...] with exactly 3"),
    ("questions.toml", '"Kumquat"', '""', "[[trivia]] number 1 needs wrong"),
    ("questions.toml", '"Kumquat"', '"gooseberry "', "[[trivia]] number 1 has the same answer twice"),
    ("questions.toml", '"Gull Island"', '"Gull Island", "One More"', "[[movies]] number 1 needs wrong = [...] with exactly 5"),
    ("questions.toml", "year = 1991", 'year = "1991"', "[[movies]] number 1 needs year = a number"),
    ("questions.toml", 'video = "fakeclip001"', "", "[[movies]] number 1 needs video"),
    ("questions.toml", '"fakeclip001"', '"https://www.youtube.com/watch?v=fakeclip001"', "[[movies]] number 1 needs video = the 11 characters"),
    ("questions.toml", "start = 20", "", "[[movies]] number 1 needs start"),
    ("questions.toml", 'right = "Gooseberry"', 'right = "Gooseberry', "questions.toml can't be read"),
])
def test_each_mistake_stops_the_start_and_says_where(tmp_path, monkeypatch, name, old, new, says):
    with pytest.raises(SystemExit) as stop:
        load(monkeypatch, changed(tmp_path, name, old, new))
    assert str(stop.value).startswith("The party can't start: ") and says in str(stop.value)


@pytest.mark.parametrize("game", ["trivia", "movies"])
def test_a_round_with_no_entries_stops_the_start(tmp_path, monkeypatch, game):
    folder = changed(tmp_path, "party.toml", "", "")
    text = (folder / "questions.toml").read_text("utf-8")
    (folder / "questions.toml").write_text(text.replace(f"[[{game}]]", "[[other]]"), "utf-8")
    with pytest.raises(SystemExit, match=rf"at least one \[\[{game}\]\]"):
        load(monkeypatch, folder)


def test_a_missing_file_is_named(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="party.toml is missing"):
        load(monkeypatch, tmp_path)


def test_the_questions_that_ship_with_the_game_load_with_no_answer_twice(monkeypatch):
    c = load(monkeypatch, ROOT)["CONTENT"]  # the loader refuses the same answer twice in one entry
    for game in ("trivia", "movies"):
        asked = [q.get("title", q["text"]) for q in c[game]]
        assert len(asked) == len(set(asked)), game


def test_math_sheet_is_fifteen_multiplications_hardest_last():
    sheet = CONTENT["math"]
    for i, p in enumerate(sheet):
        assert re.fullmatch(r"\d+ × [2-9]", p["text"]), i
        assert p["answer"] == eval(p["text"].replace("×", "*")), i
    assert len({tuple(sorted(p["text"].split(" × "))) for p in sheet}) == 15, "8 × 3 and 3 × 8 are the same fact"
    assert 10 <= int(sheet[14]["text"].split()[0]) <= 99
    assert sheet[14]["answer"] >= 2 * max(p["answer"] for p in sheet[:14]), "clearly the hardest"


def test_at_least_sixty_different_titles():
    assert len(TITLES) == len(set(TITLES)) >= 60
    assert all(t.startswith("the ") and len(t) <= 32 for t in TITLES)
