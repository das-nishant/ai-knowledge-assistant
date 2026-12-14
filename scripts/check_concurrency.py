"""Run python -m scripts.check_concurrency in a fresh process.

Exercise overlapping authenticated requests in-process using disposable SQLite.
Timings include app work and ASGI transport, excluding network and AI inference.
"""
import asyncio
import math
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from time import perf_counter

import httpx


async def exercise(client, index):
    email = f"user{index}@example.com"
    registration = await client.post("/auth/register", json={
        "name": f"User {index}", "email": email, "password": secrets.token_hex(16),
    })
    registration.raise_for_status()
    token = registration.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    durations = []
    for _ in range(10):
        start = perf_counter()
        profile = await client.get("/auth/me", headers=headers)
        durations.append(perf_counter() - start)
        profile.raise_for_status()
        if profile.json()["email"] != email:
            raise RuntimeError("Incorrect profile returned")
    return durations


async def main():
    with TemporaryDirectory() as tmp:
        os.environ.update(
            ENVIRONMENT="test", DATABASE_URL=f"sqlite:///{tmp}/load.db",
            SECRET_KEY=secrets.token_hex(32), GROQ_API_KEY="",
            UPLOAD_DIR=str(Path(tmp) / "uploads"), CHROMA_PERSIST_DIR=str(Path(tmp) / "vectors"),
        )
        from app.main import app, engine
        try:
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                results = await asyncio.gather(*(exercise(client, i) for i in range(4)))
            times = sorted(t for group in results for t in group)
            p95 = times[math.ceil(len(times) * 0.95) - 1]
            print(f"{len(results)} users, {len(times)} correct profiles, p95 {p95 * 1000:.1f} ms")
        finally:
            engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
