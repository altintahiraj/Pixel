"""Test settings: live pipeline, offline LLM (cached answers), and a fresh SQLite database per test.

Set before app.main is imported, so .env cannot switch tests to the mock data or a live provider.
A template database (the 10 real cases, facts extracted once) is built per session and copied per test.
"""
import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="pixel-tests-"))
os.environ["DATA_SOURCE"] = "pipeline"
os.environ["LLM_PROVIDER"] = "mock"
os.environ["PIXEL_DB"] = str(_TMP / "test.db")
TEMPLATE = _TMP / "template.db"


@pytest.fixture(scope="session")
def template_db():
    from app import db
    os.environ["PIXEL_DB"] = str(TEMPLATE)
    with db.session():
        pass
    os.environ["PIXEL_DB"] = str(_TMP / "test.db")
    return TEMPLATE


@pytest.fixture(autouse=True)
def fresh_db(template_db):
    target = Path(os.environ["PIXEL_DB"])
    shutil.copyfile(template_db, target)
    yield
    target.unlink(missing_ok=True)
