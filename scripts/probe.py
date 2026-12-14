"""Run python -m scripts.probe https://api.example.com from a scheduled monitor.

Alert on repeated nonzero exits. Exit 1 means liveness failed, 2 means the
database or readiness response failed. No requests are made to AI providers.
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
            response.raise_for_status()
            body = response.json()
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
    print(["ready", "liveness failed", "readiness failed"][result])
    sys.exit(result)


if __name__ == "__main__":
    main()
