"""Every call is counted, and the daily limit stops the next one."""
import pytest
from conftest import ANA, document, sample
from sqlalchemy import select

from business_agents import config
from business_agents.llm import ModelError, Usage
from business_agents.offline import OfflineModel
from business_agents.store import usage

CLEAN = document(sample("clean"))


class Paid(OfflineModel):
    """Answers like the offline model, but each call costs $0.006."""

    def __init__(self):
        super().__init__()
        self.model, self.calls = "gpt-6.1-terra", 0

    def generate(self, system, user, schema):
        self.calls += 1
        return super().generate(system, user, schema)[0], Usage(self.model, 1000, 1000)


def test_each_call_is_recorded_with_its_cost(make):
    service = make(Paid())
    run = service.run(service.submit(ANA, CLEAN))
    rows = service.store.rows(select(usage))
    assert len(rows) == 2 and run["cost_usd"] == pytest.approx(0.012) == pytest.approx(service.numbers()["spent_today_usd"])


def test_the_daily_limit_stops_the_next_call(make, monkeypatch):
    service = make(Paid())
    service.submit(ANA, CLEAN)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 0.02)
    run = service.run(service.submit(ANA, CLEAN))
    assert service.model.calls == 2                          # none was added
    assert run["status"] == "error" and "daily limit" in run["reason"] and run["approval"] is None


def test_a_failed_call_is_also_paid_and_the_run_ends_safely(make):
    class Fails(Paid):
        def generate(self, *_):
            raise ModelError("the answer was cut off", Usage(self.model, 1000, 1000))
    service = make(Fails())
    run = service.run(service.submit(ANA, CLEAN))
    assert (run["status"], run["approval"]) == ("error", None) and service.numbers()["spent_today_usd"] == 0.006
