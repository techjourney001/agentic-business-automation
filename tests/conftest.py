import json

import pytest

from business_agents.config import DATA, ROOT
from business_agents.offline import OfflineModel
from business_agents.service import Person, Service
from business_agents.store import Store

CASES = json.loads((ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))
ANA, BEN = Person("Ana", "preparer"), Person("Ben", "approver")


def document(case: dict) -> str:
    return (DATA / case["file"]).read_text(encoding="utf-8")


def sample(scenario: str, kind: str = "invoice") -> dict:
    return next(c for c in CASES if c["scenario"] == scenario and c["type"] == kind)


class Changed(OfflineModel):
    """The offline model with a changed answer, to see what the rules do with a wrong one."""

    def __init__(self, **changes):
        super().__init__()
        self.changes, self.prompts = changes, []

    def generate(self, system, user, schema):
        answer, usage = super().generate(system, user, schema)
        self.prompts.append(user)
        changes = {k: v for k, v in self.changes.items() if k in schema.model_fields}
        return answer.model_copy(update=changes), usage


@pytest.fixture
def make(tmp_path, monkeypatch):
    """A service with a new database. Set TEST_DATABASE_URL to run the same tests on PostgreSQL."""
    import os

    from sqlalchemy import create_engine, text
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        with create_engine(url).begin() as db:
            db.execute(text("DROP SCHEMA public CASCADE"))
            db.execute(text("CREATE SCHEMA public"))
    made = []

    def build(model=None) -> Service:
        made.append(Service(Store(url or f"sqlite:///{(tmp_path / 'test.db').as_posix()}", DATA), model or OfflineModel()))
        return made[-1]
    yield build
    for service in made:
        service.store.engine.dispose()


@pytest.fixture
def service(make):
    return make()
