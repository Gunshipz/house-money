"""One event loop for the whole run. By default the test client starts one per request, and each needs a new socket pair:
on Windows one in some thousands never connects, and the run hangs for good."""
import os
from contextlib import contextmanager
from pathlib import Path

import pytest
from anyio.from_thread import start_blocking_portal
from starlette.testclient import TestClient

# the tests' own settings and made-up questions, set before anything imports the app: owners replace the ones in the repo root
os.environ["PARTY_FILES"] = str(Path(__file__).parent / "files")


@pytest.fixture(scope="session", autouse=True)
def one_loop():
    with start_blocking_portal() as portal:
        TestClient._portal_factory = contextmanager(lambda self: (yield portal))
        yield
