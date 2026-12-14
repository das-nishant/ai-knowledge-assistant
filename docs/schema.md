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
