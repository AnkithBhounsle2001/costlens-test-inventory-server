"""App server tests. The database is replaced by a small fake, so no Azure, network or PostgreSQL is needed."""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "server"))
import app  # noqa: E402
import inventory  # noqa: E402

NOW = datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc)


class FakeStore:
    """Behaves like app.Store over a dict."""

    def __init__(self, healthy=True):
        self.items, self.healthy = {}, healthy

    def _row(self, sku):
        item = self.items[sku]
        return (sku, item["name"], item["quantity"], item["reorder_level"], NOW)

    def ping(self):
        if not self.healthy:
            raise ConnectionError("database down")
        return True

    def create(self, item):
        if item["sku"] in self.items:
            return None
        self.items[item["sku"]] = dict(item)
        return self._row(item["sku"])

    def get(self, sku):
        return self._row(sku) if sku in self.items else None

    def adjust(self, sku, delta):
        if sku not in self.items or self.items[sku]["quantity"] + delta < 0:
            return None
        self.items[sku]["quantity"] += delta
        return self._row(sku)

    def list(self, low_stock):
        rows = [self._row(s) for s in sorted(self.items)]
        return [r for r in rows if r[2] <= r[3]] if low_stock else rows


ITEM = {"sku": "SKU-0001", "name": "Packing tape", "quantity": 10, "reorder_level": 5}


def test_new_item_is_validated_and_trimmed():
    assert inventory.new_item({**ITEM, "name": "  Packing tape "})["name"] == "Packing tape"
    assert inventory.new_item({"sku": "ABC", "name": "x"})["quantity"] == 0


@pytest.mark.parametrize("body", [
    {**ITEM, "sku": "sku-1"}, {**ITEM, "sku": "AB"}, {**ITEM, "name": ""}, {**ITEM, "name": "x" * 101},
    {**ITEM, "quantity": -1}, {**ITEM, "quantity": 1.5}, {**ITEM, "quantity": True}, {**ITEM, "reorder_level": "3"},
    [], None,
])
def test_bad_items_are_refused(body):
    with pytest.raises(inventory.Invalid):
        inventory.new_item(body)


@pytest.mark.parametrize("body", [{"delta": 0}, {"delta": "5"}, {}, {"delta": 2.0}, None])
def test_bad_adjustments_are_refused(body):
    with pytest.raises(inventory.Invalid):
        inventory.adjustment(body)


def test_public_marks_low_stock():
    assert inventory.public(("A-1", "x", 5, 5, NOW))["low_stock"] is True
    assert inventory.public(("A-1", "x", 6, 5, NOW))["low_stock"] is False


def test_create_read_and_conflict():
    store = FakeStore()
    assert app.handle(store, "POST", "/items", ITEM)[0] == 201
    assert app.handle(store, "POST", "/items", ITEM)[0] == 409
    status, answer = app.handle(store, "GET", "/items/SKU-0001", None)
    assert status == 200 and answer["quantity"] == 10
    assert app.handle(store, "GET", "/items/SKU-9999", None)[0] == 404


def test_adjust_receives_ships_and_refuses_negative_stock():
    store = FakeStore()
    app.handle(store, "POST", "/items", ITEM)
    assert app.handle(store, "POST", "/items/SKU-0001/adjust", {"delta": -7})[1]["quantity"] == 3
    assert app.handle(store, "POST", "/items/SKU-0001/adjust", {"delta": -4})[0] == 409
    assert app.handle(store, "POST", "/items/SKU-0001/adjust", {"delta": 4})[1]["quantity"] == 7
    assert app.handle(store, "POST", "/items/SKU-0404/adjust", {"delta": 1})[0] == 404


def test_low_stock_list():
    store = FakeStore()
    app.handle(store, "POST", "/items", ITEM)
    app.handle(store, "POST", "/items", {**ITEM, "sku": "SKU-0002", "quantity": 2})
    assert [i["sku"] for i in app.handle(store, "GET", "/items?low_stock=true", None)[1]["items"]] == ["SKU-0002"]
    assert len(app.handle(store, "GET", "/items", None)[1]["items"]) == 2


def test_bad_input_is_400_and_unknown_path_is_404():
    store = FakeStore()
    assert app.handle(store, "POST", "/items", {"sku": "x"})[0] == 400
    assert app.handle(store, "GET", "/items/bad sku", None)[0] == 400
    assert app.handle(store, "DELETE", "/items/SKU-0001", None)[0] == 404


def test_health_reports_database_trouble_as_503():
    assert app.handle(FakeStore(), "GET", "/health", None) == (200, {"status": "ok", "database": True})
    assert app.handle(FakeStore(healthy=False), "GET", "/health", None)[0] == 503


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=()):
        if self.connection.broken:
            raise ConnectionError("connection lost")
        self.connection.statements.append(sql)

    def fetchone(self):
        return (1,)


class FakeConnection:
    def __init__(self):
        self.broken, self.closed, self.statements, self.autocommit = False, False, [], False

    def cursor(self):
        return FakeCursor(self)

    def close(self):
        self.closed = True


def test_store_creates_the_table_and_reconnects_after_a_failure():
    connections = []

    def connect():
        connections.append(FakeConnection())
        return connections[-1]

    store = app.Store(connect)
    assert store.ping()
    assert "CREATE TABLE IF NOT EXISTS items" in connections[0].statements[0]
    assert connections[0].autocommit
    connections[0].broken = True
    with pytest.raises(ConnectionError):
        store.ping()
    assert connections[0].closed
    assert store.ping() and len(connections) == 2


def test_http_server_answers_json_and_names_the_server():
    import json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    app.Handler.store = FakeStore()
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        request = urllib.request.Request(base + "/items", data=json.dumps(ITEM).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request) as response:
            assert response.status == 201
            assert response.headers["X-Served-By"] == app.SERVER_NAME
            assert json.load(response)["sku"] == "SKU-0001"
        for body, status in [(b"{not json", 400), (b"x" * 5000, 413)]:
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(urllib.request.Request(base + "/items", data=body, method="POST"))
            assert error.value.code == status
    finally:
        server.shutdown()
