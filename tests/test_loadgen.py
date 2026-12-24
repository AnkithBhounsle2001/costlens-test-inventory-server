"""Load generator tests. azure.functions is replaced by a fake, so the Azure SDK isn't needed."""
import importlib.util
import random
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "loadgen" / "function_app.py"


@pytest.fixture
def loadgen(monkeypatch):
    functions = types.ModuleType("azure.functions")

    class FunctionApp:
        def timer_trigger(self, **_):
            return lambda f: f

    functions.FunctionApp, functions.TimerRequest = FunctionApp, object
    azure = types.ModuleType("azure")
    azure.functions = functions
    monkeypatch.setitem(sys.modules, "azure", azure)
    monkeypatch.setitem(sys.modules, "azure.functions", functions)
    spec = importlib.util.spec_from_file_location("loadgen_app", SRC)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("utc, expected", [
    (datetime(2026, 12, 24, 3, 29, tzinfo=timezone.utc), False),  # Thursday 8:59 am IST
    (datetime(2026, 12, 24, 3, 30, tzinfo=timezone.utc), True),   # 9:00 am IST
    (datetime(2026, 12, 24, 13, 29, tzinfo=timezone.utc), True),  # 6:59 pm IST
    (datetime(2026, 12, 24, 13, 30, tzinfo=timezone.utc), False),  # 7:00 pm IST
    (datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc), False),   # Saturday
])
def test_traffic_only_on_weekdays_9_to_7_ist(loadgen, utc, expected):
    assert loadgen.in_window(utc) is expected


def test_each_run_sends_ten_requests_of_every_kind(loadgen):
    steps = loadgen.plan_requests(random.Random(1))
    assert len(steps) == 10
    assert steps[0][:2] == ("POST", "/items")
    assert sum(1 for m, p, _ in steps if m == "GET" and p.startswith("/items/SKU-")) == 6
    assert sum(1 for m, p, _ in steps if p.endswith("/adjust")) == 2
    assert steps[-1][:2] == ("GET", "/items?low_stock=true")


def test_normal_answers_pass_and_count_servers(loadgen):
    answers = iter([(201, "vm-1"), (404, "vm-2"), (409, "vm-1")] + [(200, "vm-2")] * 7)
    summary = loadgen.run(send=lambda *_: next(answers), rng=random.Random(2))
    assert summary == {"sent": 10, "failed": 0, "served_by": {"vm-1": 2, "vm-2": 8}}


def test_server_errors_and_no_answer_fail_the_run(loadgen):
    answers = iter([(503, "vm-1"), (0, "")] + [(200, "vm-2")] * 8)
    with pytest.raises(RuntimeError, match="2 of 10"):
        loadgen.run(send=lambda *_: next(answers), rng=random.Random(3))


def test_timer_matches_the_window(loadgen):
    text = SRC.read_text(encoding="utf-8")
    assert 'schedule="0 * 3-13 * * 1-5"' in text
