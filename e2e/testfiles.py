"""First import of every browser test: the server it starts, and the test itself, use the tests' own settings and made-up
questions (tests/files), never the ones in the repo root."""
import os
from pathlib import Path

os.environ["PARTY_FILES"] = str(Path(__file__).resolve().parent.parent / "tests" / "files")
