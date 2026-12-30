import os

import pytest
from sqlalchemy.orm import Session

from app.db import create_tables, make_engine
from app.models import Base


@pytest.fixture
def engine(tmp_path):
    """SQLite locally; CI sets TEST_DATABASE_URL to run the same tests on Postgres."""
    engine = make_engine(os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.drop_all(engine)
    create_tables(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as session:
        yield session
