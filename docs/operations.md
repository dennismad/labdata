# Operations

## Deployments

Run `alembic upgrade head` and `labdata ontology load` as a single deployment
job before starting or replacing application replicas. Do not run migrations in
every web replica. The Compose `migrate` service demonstrates this boundary.

Configure `LABDATA_WEB_API_KEY` through a secret manager and do not enable
anonymous mode outside an isolated local environment. Persist both PostgreSQL
and `LABDATA_STORAGE_ROOT`; the catalog and content-addressed archive form one
logical backup set.

## Backup and restore

Create a consistent database backup with PostgreSQL's custom format:

```bash
pg_dump --format=custom --file=labdata.dump "$LABDATA_DATABASE_URL"
```

Snapshot or copy the managed storage volume after the database backup. Record
the Alembic revision (`alembic current`) with the backup.

Restore into an empty database, then restore the matching storage snapshot:

```bash
createdb labdata_restore
pg_restore --clean --if-exists --no-owner --dbname=labdata_restore labdata.dump
```

Test restores periodically in an isolated environment. Verify that catalog
counts match, sample downloads pass hash verification, and the application
reports healthy before treating a backup process as reliable.
