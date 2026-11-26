"""Test settings: live pipeline, offline LLM (cached answers), and a throwaway state file per test.

Set before app.main is imported, so .env cannot switch tests to the mock data or a live provider.
"""
import os
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="pixel-tests-"))
os.environ["DATA_SOURCE"] = "pipeline"
os.environ["LLM_PROVIDER"] = "mock"
os.environ["PIXEL_STATE"] = str(_TMP / "state.json")


@pytest.fixture(autouse=True)
def fresh_state():
    p = Path(os.environ["PIXEL_STATE"])
    p.unlink(missing_ok=True)
    yield
    p.unlink(missing_ok=True)
