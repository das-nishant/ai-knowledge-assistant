# Database releases

Back up the database first. With the release environment configured, run
`python -m app.core.migrations` against a restored staging copy before deploying.
Run the same command against the release database. Startup also performs this
check. The database user needs schema creation and alteration privileges.
The first revision adopts the existing startup upgrades. PostgreSQL serializes
workers with a transaction advisory lock. SQLite takes a write lock.

Check `SELECT revision FROM assistant_migrations ORDER BY revision` for a
continuous sequence starting at 1. The original baseline runs before Alembic in the same transaction. Add new revisions under `migrations/versions` and check `python -m alembic current`.
Test fresh installs and upgrades from the previous release. Keep the current
ORM bootstrap in mind when adding columns. A failed migration rolls back the
transaction. For a committed incompatible change, restore the matching backup
and application release. There are no automatic downgrades.

## Background indexing in revision 0012

Stop older workers before upgrading. The migration adds nullable ownership and
heartbeat fields to documents. Existing processing rows without an owner
remain eligible for recovery. No Redis service is required.

Fresh uploads and recovery share two indexing threads per application process.
A worker claims a processing document in a short database transaction and renews
its claim every minute. After five minutes without renewal another worker can
take over. The previous worker cannot publish results or record a failure after
takeover. A long outage can still cause repeated computation.

PostgreSQL scans for interrupted uploads every minute, in batches of five.
SQLite supports the ownership checks but has no automatic recovery scan.
Keep one application instance with local Chroma storage. These database claims
do not make independent local vector stores interchangeable. Manual reindex
requests retain their separate version check.
