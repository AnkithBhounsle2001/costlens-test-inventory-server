"""Load generator: behaves like the stock team using the Inventory App. Each run sends 10 requests to the internal load
balancer, on weekdays from 9 am to 7 pm IST."""
import json
import logging
import os
import random
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, time, timezone

import azure.functions as func

app = func.FunctionApp()

# 9 am to 7 pm IST, in UTC. The timer starts at 03:00 UTC, so minutes before 03:30 are skipped.
WINDOW_START, WINDOW_END = time(3, 30), time(13, 30)
SKUS = [f"SKU-{n:04d}" for n in range(1, 201)]
NAMES = ("Steel bolt M8", "Packing tape", "Safety gloves", "Cable tie pack", "Label roll", "Pallet wrap")


def in_window(now):
    """True on weekdays between 9 am and 7 pm IST."""
    return now.weekday() < 5 and WINDOW_START <= now.time() < WINDOW_END


def plan_requests(rng):
    """One run: add an item, read six, receive or ship stock twice, and list what is running low."""
    sku = rng.choice(SKUS)
    new = {"sku": sku, "name": rng.choice(NAMES), "quantity": rng.randint(0, 200), "reorder_level": rng.randint(5, 30)}
    steps = [("POST", "/items", new)]
    steps += [("GET", f"/items/{rng.choice(SKUS)}", None) for _ in range(6)]
    steps += [("POST", f"/items/{rng.choice(SKUS)}/adjust", {"delta": rng.choice([-5, -2, 3, 10])}) for _ in range(2)]
    steps.append(("GET", "/items?low_stock=true", None))
    return steps


def send(method, path, body=None):
    """Send one request; returns the status and the server that answered. Status 0 means no answer."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    request = urllib.request.Request(os.environ["API_URL"].rstrip("/") + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.headers.get("X-Served-By", "")
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("X-Served-By", "")
    except (urllib.error.URLError, TimeoutError):
        return 0, ""


def run(send=send, rng=random):
    results = [send(method, path, body) for method, path, body in plan_requests(rng)]
    # 404 (item not added yet) and 409 (already added, or not enough stock) are normal answers.
    failed = [status for status, _ in results if status == 0 or status >= 500 or status in (400, 413)]
    summary = {"sent": len(results), "failed": len(failed), "served_by": dict(Counter(s for _, s in results if s))}
    logging.info(json.dumps(summary))
    if failed:
        raise RuntimeError(f"{len(failed)} of {len(results)} requests failed: {sorted(set(failed))}")
    return summary


@app.timer_trigger(schedule="0 * 3-13 * * 1-5", arg_name="timer", run_on_startup=False)
def loadgen(timer: func.TimerRequest) -> None:
    if os.environ.get("TRAFFIC_ENABLED", "true") == "true" and in_window(datetime.now(timezone.utc)):
        run()
