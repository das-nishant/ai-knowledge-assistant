"""Run python -m scripts.probe https://api.example.com from a scheduled monitor.

Alert on repeated nonzero exits. Exit 1 means liveness failed, 2 means the
database or readiness response failed. Exit 3 means storage failed. No requests are made to AI providers.
"""
import argparse
import sys

import httpx


def check(client):
    for code, path, fields in [
        (1, "/live", {"status": "alive"}),
        (2, "/health", {"status": "healthy", "database": "connected"}),
    ]:
        try:
            response = client.get(path)
            body = response.json()
            if code == 2 and isinstance(body, dict) and body.get("railway_storage", "unknown") not in ("unknown", "configured"):
                return 3
            response.raise_for_status()
            if not isinstance(body, dict) or not fields.items() <= body.items():
                return code
        except (httpx.HTTPError, ValueError):
            return code
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=5) as client:
        result = check(client)
    print(["ready", "liveness failed", "readiness failed", "storage failed"][result])
    sys.exit(result)


if __name__ == "__main__":
    main()
