# Contributing

## Run it for development

You need Python 3.11 or newer (Docker uses 3.12).

```
pip install -r requirements.txt
PARTY_KEY=yourcode PARTY_DATA=data uvicorn app.main:app --host 0.0.0.0 --port 8000
```

In Windows PowerShell:

```
pip install -r requirements.txt
$env:PARTY_KEY="yourcode"; $env:PARTY_DATA="data"
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Keep one worker, because the game lives in memory. `PARTY_FILES` points to another folder with its own `party.toml` and `questions.toml`.

## Run the tests

Rules tests need no server and no browser. One of them needs Node.js.

```
pip install -r requirements.txt pytest httpx
pytest tests
```

Browser tests are in `e2e/`:

```
pip install playwright httpx pillow numpy
python -m playwright install chromium webkit
python e2e/auction.py
```

`e2e/cases.sh` lists them all. The full run takes a long time, so run the ones your change can break. Never point them at a game that real people are playing: some of them erase players.

## What is welcome

- Bug fixes, with a test that fails without the fix.
- Clearer words for guests and hosts.
- Better support for old phones and accessibility. Guest pages use old-style JavaScript on purpose.
- Small pull requests. For a new feature, open an issue first.

The numbers for money live in `app/main.py` and `app/auction.py`. The words guests see about them are in `app/static/common.js`. Change both together, and `tests/test_rules_shown.py` checks that they agree.

Add a line to `CHANGELOG.md`.

## Never put real answers in issues

Don't paste your questions, answers or movie titles into issues or pull requests. Your guests might read them. Use a made-up example.
