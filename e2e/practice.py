"""A practice server for run.py: the real game, but the hosts press Reveal, a question lasts 30 seconds,
the bidding clock after a bid is 11 seconds longer and "Get ready" is short. Those two stage trouble (a phone dies, a guest joins late) that takes longer than the party's 10 seconds. auto.py plays with nothing changed.

    PARTY_KEY=1225 PARTY_DATA=<empty folder> python e2e/practice.py 8812"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).parent.parent))
import app.main as m

m.auto_reveal = lambda: None
m.LEAD, m.CLIP_LEAD = 1.5, 0
m.LIMIT.update(warmup=30, trivia=30, movies=30)
clock = m.au.clock  # 8 s after a bid is too short to check eleven screens on a busy computer
m.au.clock = lambda bids: clock(bids) + (11 if bids else 0)
uvicorn.run(m.app, port=int(sys.argv[1]), log_level="warning")
