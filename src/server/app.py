"""Inventory app: a small HTTP API over PostgreSQL. Runs on each app server as a systemd service.

It signs in to the database with the server's managed identity: the password is a Microsoft Entra token from the
instance metadata service.
"""
import json
import logging
import os
import re
import socket
import sys
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inventory  # noqa: E402

COLUMNS = "sku, name, quantity, reorder_level, updated_at"
SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    sku           text PRIMARY KEY,
    name          text NOT NULL,
    quantity      integer NOT NULL CHECK (quantity >= 0),
    reorder_level integer NOT NULL DEFAULT 0 CHECK (reorder_level >= 0),
    updated_at    timestamptz NOT NULL DEFAULT now()
)
"""
ITEM_PATH = re.compile(r"^/items/([^/]+)$")
ADJUST_PATH = re.compile(r"^/items/([^/]+)/adjust$")
SERVER_NAME = socket.gethostname()
MAX_BODY = 4096


def database_token():
    """An Entra token for Azure Database for PostgreSQL, from this server's user-assigned identity."""
    query = urllib.parse.urlencode({
        "api-version": "2018-02-01",
        "resource": "https://ossrdbms-aad.database.windows.net",
        "client_id": os.environ["IDENTITY_CLIENT_ID"],
    })
    request = urllib.request.Request(f"http://169.254.169.254/metadata/identity/oauth2/token?{query}",
                                     headers={"Metadata": "true"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)["access_token"]


class Store:
    """Items in PostgreSQL. One connection per thread, opened again after a failure."""

    def __init__(self, connect):
        self.connect = connect
        self.local = threading.local()

    def _connection(self):
        if getattr(self.local, "connection", None) is None:
            connection = self.connect()
            connection.autocommit = True
            with connection.cursor() as cursor:
                cursor.execute(SCHEMA)  # the first connection creates the table
            self.local.connection = connection
        return self.local.connection

    def run(self, sql, params=(), fetch="one"):
        try:
            with self._connection().cursor() as cursor:
                cursor.execute(sql, params)
                return cursor.fetchone() if fetch == "one" else cursor.fetchall()
        except Exception:
            connection, self.local.connection = getattr(self.local, "connection", None), None
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
            raise

    def ping(self):
        return self.run("SELECT 1")[0] == 1

    def create(self, item):
        return self.run(
            f"INSERT INTO items (sku, name, quantity, reorder_level) VALUES (%s, %s, %s, %s) "
            f"ON CONFLICT (sku) DO NOTHING RETURNING {COLUMNS}",
            (item["sku"], item["name"], item["quantity"], item["reorder_level"]))

    def get(self, sku):
        return self.run(f"SELECT {COLUMNS} FROM items WHERE sku = %s", (sku,))

    def adjust(self, sku, delta):
        return self.run(
            f"UPDATE items SET quantity = quantity + %s, updated_at = now() "
            f"WHERE sku = %s AND quantity + %s >= 0 RETURNING {COLUMNS}",
            (delta, sku, delta))

    def list(self, low_stock):
        where = "WHERE quantity <= reorder_level " if low_stock else ""
        return self.run(f"SELECT {COLUMNS} FROM items {where}ORDER BY sku LIMIT %s", (inventory.LIST_LIMIT,),
                        fetch="all")


def handle(store, method, path, body):
    """Answer one request: returns (status, JSON-ready answer). Kept apart from the HTTP server for testing."""
    url = urllib.parse.urlsplit(path)
    try:
        if method == "GET" and url.path == "/health":
            return 200, {"status": "ok", "database": store.ping()}
        if method == "GET" and url.path == "/items":
            low_stock = urllib.parse.parse_qs(url.query).get("low_stock", ["false"])[0] == "true"
            return 200, {"items": [inventory.public(row) for row in store.list(low_stock)]}
        if method == "POST" and url.path == "/items":
            row = store.create(inventory.new_item(body))
            return (201, inventory.public(row)) if row else (409, {"error": "an item with this sku exists"})
        match = ITEM_PATH.match(url.path)
        if method == "GET" and match:
            row = store.get(inventory.check_sku(match.group(1)))
            return (200, inventory.public(row)) if row else (404, {"error": "no such item"})
        match = ADJUST_PATH.match(url.path)
        if method == "POST" and match:
            sku, delta = inventory.check_sku(match.group(1)), inventory.adjustment(body)
            row = store.adjust(sku, delta)
            if row:
                return 200, inventory.public(row)
            if store.get(sku) is None:
                return 404, {"error": "no such item"}
            return 409, {"error": "not enough stock"}
        return 404, {"error": "not found"}
    except inventory.Invalid as error:
        return 400, {"error": str(error)}
    except Exception:
        logging.exception("request failed")
        return 503, {"error": "the database is unavailable"}


class Handler(BaseHTTPRequestHandler):
    store = None

    def _answer(self, method):
        body = None
        if method == "POST":
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._send(413, {"error": "request too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"null")
            except ValueError:
                return self._send(400, {"error": "send valid JSON"})
        self._send(*handle(self.store, method, self.path, body))

    def _send(self, status, answer):
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Served-By", SERVER_NAME)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._answer("GET")

    def do_POST(self):
        self._answer("POST")

    def log_message(self, format, *args):
        logging.info("%s %s", self.address_string(), format % args)


def main():
    import psycopg2

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    def connect():
        return psycopg2.connect(host=os.environ["DB_HOST"], dbname=os.environ["DB_NAME"], user=os.environ["DB_USER"],
                                password=database_token(), sslmode="require", connect_timeout=10)

    Handler.store = Store(connect)
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()


if __name__ == "__main__":
    main()
