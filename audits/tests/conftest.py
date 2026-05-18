import pytest

from audits.db import configure_engine, init_db
from audits.models import Base
from truetoken.settings import settings


@pytest.fixture(autouse=True)
def isolate_database_and_baselines(tmp_path, monkeypatch):
    db_path = tmp_path / "test.sqlite3"
    database_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    engine = configure_engine(database_url)
    Base.metadata.drop_all(bind=engine)
    init_db()

    settings.BASELINE_DIR = tmp_path / "baselines"
    settings.TRUETOKEN_FERNET_KEY = ""
    settings.JUDGE_API_KEY = ""
    settings.JUDGE_BASE_URL = "https://api.openai.com/v1"
    settings.JUDGE_MODEL = "gpt-4o-mini"
    yield
