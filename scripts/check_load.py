"""Mixed in-process workload. Use a fresh process and a disposable PostgreSQL database."""
import argparse
import asyncio
from collections import defaultdict
from contextlib import ExitStack, contextmanager
import json
from math import ceil
import os
from pathlib import Path
import secrets
import tempfile
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateSchema, DropSchema


@contextmanager
def isolated_schema(url):
    admin = create_engine(url)
    if admin.dialect.name != "postgresql":
        raise ValueError("LOAD_TEST_DATABASE_URL must point to disposable PostgreSQL")
    schema = "load_" + uuid4().hex
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        target = admin.url.update_query_dict({"options": f"-csearch_path={schema}"})
        yield target.render_as_string(hide_password=False)
    finally:
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


class SyntheticChain:
    def stream(self, inputs):
        yield "Indexed "
        yield "answer [Page 1]"


async def workload(client, users, rounds):
    times = defaultdict(list)

    async def send(method, path, **kwargs):
        start = perf_counter()
        result = await client.request(method, path, **kwargs)
        times[path].append(1000 * (perf_counter() - start))
        result.raise_for_status()
        return result

    async def exercise(index):
        email = f"user{index}@example.org"
        marker = uuid4().hex
        account = await send("POST", "/auth/register", json={
            "name": f"Reader {index}", "email": email, "password": secrets.token_hex(16),
        })
        headers = {"Authorization": "Bearer " + account.json()["access_token"]}
        upload = await send("POST", "/documents/upload", headers=headers,
                            files={"file": ("same.txt", f"Orchard code {marker}", "text/plain")})
        doc_id = upload.json()["id"]
        for _ in range(rounds):
            profile = await send("GET", "/auth/me", headers=headers)
            if profile.json()["email"] != email:
                raise RuntimeError("Profile mismatch")
            docs = (await send("GET", "/documents", headers=headers)).json()
            if [(doc["id"], doc["status"]) for doc in docs] != [(doc_id, "indexed")]:
                raise RuntimeError("Unexpected library or indexing failure")
            response = await send("POST", "/chat/stream", headers=headers,
                                  json={"message": "What is the orchard code?"})
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            if [event["type"] for event in events] != ["token", "token", "done"]:
                raise RuntimeError("Stream did not finish correctly")
            sources = events[-1]["sources"]
            if not sources or any(s["document_id"] != doc_id or marker not in s["content"] for s in sources):
                raise RuntimeError("Unexpected citation or missing evidence")

    start = perf_counter()
    results = await asyncio.gather(*(exercise(i) for i in range(users)), return_exceptions=True)
    elapsed = perf_counter() - start
    errors = [type(result).__name__ for result in results if isinstance(result, BaseException)]
    print(json.dumps({
        "users": users, "rounds": rounds, "failed_users": errors,
        "requests_per_second": round(sum(map(len, times.values())) / elapsed, 2),
        "paths": {path: {"requests": len(values), "p95_ms": round(sorted(values)[ceil(len(values)*.95)-1], 1)}
                  for path, values in times.items()},
    }, indent=2))
    if errors:
        raise SystemExit("Load check failed")


async def main(users, rounds):
    url = os.getenv("LOAD_TEST_DATABASE_URL")
    if not url:
        raise SystemExit("Set LOAD_TEST_DATABASE_URL to a disposable PostgreSQL database")
    with tempfile.TemporaryDirectory() as tmp, isolated_schema(url) as target, ExitStack() as stack:
        os.environ.update(ENVIRONMENT="test", DATABASE_URL=target, SECRET_KEY=secrets.token_hex(32),
                          GROQ_API_KEY="", SMTP_HOST="", HF_HUB_OFFLINE="1", REQUIRE_VERIFIED_EMAIL="0",
                          UPLOAD_DIR=str(Path(tmp) / "files"), CHROMA_PERSIST_DIR=str(Path(tmp) / "vectors"))
        import chromadb
        from langchain_core.embeddings import DeterministicFakeEmbedding
        from app.main import app, engine
        from app.rag import vectorstore
        from app.services import chat_service

        stack.callback(engine.dispose)
        factory = chromadb.PersistentClient

        def open_client(*args, **kwargs):
            return stack.enter_context(factory(*args, **kwargs))

        stack.enter_context(patch.object(chromadb, "PersistentClient", open_client))
        stack.enter_context(patch.object(vectorstore, "get_embedding_model", return_value=DeterministicFakeEmbedding(size=32)))
        stack.enter_context(patch.object(chat_service, "get_chain", return_value=SyntheticChain()))
        stack.enter_context(patch.object(chat_service, "generate_title", return_value="Test"))
        vectorstore.upload_collection_id()
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            await workload(client, users, rounds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users", type=int, default=4, choices=range(1, 13))
    parser.add_argument("--rounds", type=int, default=3, choices=range(1, 21))
    args = parser.parse_args()
    asyncio.run(main(args.users, args.rounds))
