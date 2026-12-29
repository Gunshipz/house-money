"""Your party: party.toml (name, address, length) and questions.toml (the questions), read once when the server starts.

A mistake in either file stops the start, with a sentence that says which entry to fix. Choices are shuffled the same way every time.
"""
import os
import random
import re
import sys
import tomllib
from pathlib import Path

FILES = Path(os.environ.get("PARTY_FILES", Path(__file__).parents[1]))
CLIP_SECONDS = 10


def _stop(message):
    sys.exit(f"The party can't start: {message}")


def _read(name):
    try:
        return tomllib.loads((FILES / name).read_text("utf-8-sig"))  # -sig: Notepad may put a mark in front
    except FileNotFoundError:
        _stop(f"{name} is missing from {FILES}.")
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        _stop(f"{name} can't be read. {e}")


def _need(where, item, key, kind=str):
    value = item.get(key)
    if type(value) is not kind or value == "":
        _stop(f'{where} needs {key} = {"a number" if kind is int else "some text in quotes"}.')
    return value


def _choices(where, item, right, count):
    wrong = item.get("wrong")
    if type(wrong) is not list or len(wrong) != count or not all(type(x) is str and x for x in wrong):
        _stop(f"{where} needs wrong = [...] with exactly {count} answers in quotes.")
    c = [right, *wrong]
    if len({x.strip().lower() for x in c}) != len(c):
        _stop(f"{where} has the same answer twice.")
    random.Random(right + item.get("question", "")).shuffle(c)
    return {"choices": c, "answer": c.index(right)}


def _question(where, item):
    return {"text": _need(where, item, "question"), **_choices(where, item, _need(where, item, "right"), 3)}


def _movie(where, item):
    title, start = _need(where, item, "title"), _need(where, item, "start", int)
    if not re.fullmatch(r"[\w-]{11}", _need(where, item, "video")):
        _stop(f"{where} needs video = the 11 characters after v= in the YouTube address, not the whole address.")
    return {"text": "Which movie is this from?", "title": title, "year": _need(where, item, "year", int), "video": item["video"],
            "start": start, "end": start + CLIP_SECONDS, **_choices(where, item, title, 5)}


def _facts():
    """8 one-digit facts, 6 two-digit by one-digit, no repeats, then the hardest one last."""
    r = random.Random(1313)
    small = r.sample([(a, b) for a in range(3, 10) for b in range(3, 10) if a >= b], 10)
    big = r.sample([(a, b) for a in range(11, 50) for b in range(3, 10) if a % 10], 10)
    facts = small[:8] + sorted(big, key=lambda x: x[0] * x[1])[:6] + [(76, 8)]
    return [{"text": f"{a} × {b}", "answer": a * b} for a, b in facts]


def _round(name, make):
    items = _questions.get(name)
    if type(items) is not list or not items:
        _stop(f"questions.toml needs at least one [[{name}]].")
    return [make(f"questions.toml: [[{name}]] number {i}", item) for i, item in enumerate(items, 1)]


_party, _questions = _read("party.toml"), _read("questions.toml")
NAME = _need("party.toml", _party, "name")
if len(NAME) > 30:
    _stop("the name in party.toml is too long for the big screen. Use 30 characters or fewer.")
ADDRESS = str(_party.get("address", "")).strip().rstrip("/")
MINUTES = _need("party.toml", _party, "minutes", int)
if ADDRESS and not ADDRESS.startswith(("http://", "https://")):
    ADDRESS = "https://" + ADDRESS
if type(_questions.get("warmup")) is not dict:
    _stop("questions.toml needs a [warmup] question.")
CONTENT = {
    "warmup": [_question("questions.toml: [warmup]", _questions["warmup"])],
    "trivia": _round("trivia", _question),
    "movies": _round("movies", _movie),
    "math": _facts(),
}
