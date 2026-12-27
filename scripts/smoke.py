"""End-to-end check of a running deployment, using only the standard library.

    python3 scripts/smoke.py http://localhost:8080

Creates a throwaway account, adds a note, asks about it, then deletes the account.
"""

import json
import secrets
import sys
import time
import urllib.request

BASE = sys.argv[1].rstrip("/") + "/api/v1"
token = None


def call(method: str, path: str, body=None) -> str:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data, headers, method=method)  # noqa: S310
    with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
        return response.read().decode()


password = secrets.token_urlsafe(16)
email = f"smoke-{secrets.token_hex(6)}@example.com"
account = {"email": email, "name": "Smoke test", "password": password}
token = json.loads(call("POST", "/auth/register", account))["access_token"]
try:
    note = {
        "title": "Tides",
        "text": "# Tides\n\nTides are caused by the gravitational pull of the Moon and the Sun.",
        "tags": [],
    }
    document = json.loads(call("POST", "/documents/note", note))["id"]
    for _ in range(90):
        status = json.loads(call("GET", f"/documents/{document}"))["status"]
        if status in ("ready", "failed"):
            break
        time.sleep(1)
    assert status == "ready", f"document is {status}"

    events = call("POST", "/assistant/ask", {"question": "What causes tides?"})
    answer = json.loads(events.strip().split("data: ")[-1])["message"]
    assert "Moon" in answer["content"] and answer["sources"], answer
    print("ok:", answer["content"])
finally:
    call("DELETE", "/auth/me", {"password": password})
