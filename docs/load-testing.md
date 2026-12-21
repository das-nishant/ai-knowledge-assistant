# Measuring concurrent API work

Run in a **fresh process** with the same application dependencies as the server.
Set `LOAD_TEST_DATABASE_URL` to a disposable PostgreSQL database. The script
creates a random schema, restricts the connection search path to it, and drops
that schema on normal exit or handled failure. Use a test role with permission
to create schemas. Never point it at a production database.

```sh
python -m scripts.check_load --users 2 --rounds 2
python -m scripts.check_load --users 4 --rounds 5
python -m scripts.check_load --users 8 --rounds 5
```

Each synthetic user registers once and indexes a different text file with the
same display name. Each round verifies the profile, lists the library and reads
a complete SSE response. The run fails on a request error, wrong identity,
unexpected document, missing citation, incorrect citation content or unfinished
stream. CI runs the smallest scenario. The CLI accepts 1–12 users and 1–20
rounds. Use small steps because simultaneous password hashes consume memory.

Record the commit, CPU, memory and PostgreSQL configuration. Compare p95 latency
per route, throughput and failed users across repeated runs. Repeat on a staging
host matching deployment resources. A rising p95 with flat throughput warrants
checking worker count, database connection waits, CPU utilization and storage
latency before increasing concurrency.

The test uses in-process ASGI, real PostgreSQL, local temporary Chroma storage,
deterministic embeddings and scripted model tokens. Upload time includes indexing.
Stream timings include the entire response. The numbers exclude external network
latency, live inference and model downloads. Measure those separately with
authorized staging traffic before setting production capacity or latency targets.
