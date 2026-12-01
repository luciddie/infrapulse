"""Run inside the protected integration app container."""
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def request(path, expected, key=None, data=None):
    headers = {}
    if key is not None:
        headers["X-API-Key"] = key
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    req = Request("http://127.0.0.1:8000" + path, headers=headers, data=data)
    try:
        with urlopen(req, timeout=5) as response:
            status = response.status
            body = response.read()
    except HTTPError as exc:
        status = exc.code
        body = exc.read()
    assert status == expected, f"{path}: expected {expected}, got {status}"
    assert os.environ["API_KEY"].encode() not in body
    print(f"{path}: {status}")


if __name__ == "__main__":
    key = os.environ["API_KEY"]
    request("/health", 200)
    request("/ready", 200)
    request("/metrics", 200)
    request("/api/devices", 401)
    request("/api/devices", 401, "wrong")
    request("/api/devices", 200, key)
    request("/api/scan", 401, data={"network": "198.51.100.0/24"})
    request("/api/scan", 403, key, {"network": "198.51.100.0/24"})
    print("PROTECTED_CONTAINER_OK")
