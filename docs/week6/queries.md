# Week 6 queries

## Part 2: Staff dashboard join

**Query** (`queries.py`, `WAITING_LIST`): joins `tickets`, `users` and `services` in one query, with an optional service filter through a named parameter.

```sql
SELECT t.id,
       u.name  AS person,
       s.name  AS service,
       t.status,
       t.created_at
FROM tickets t
JOIN users u    ON u.id = t.user_id
JOIN services s ON s.id = t.service_id
WHERE t.status IN ('waiting', 'called')
  AND (CAST(:service_id AS integer) IS NULL OR t.service_id = :service_id)
ORDER BY t.created_at, t.id
```

**Serves:** FR-04 (the barber sees who is waiting, with name and service).

### N+1 check

I loaded `/staff` once, as the first request after a Flask restart, with `SQLALCHEMY_ECHO=1`, and counted the `SELECT` statements in the log. Both counts include 2 connection-setup queries that SQLAlchemy runs on the first request (`pg_catalog.version()` and `current_schema()`).

| | SELECTs in total | Connection setup | App queries |
| --- | --- | --- | --- |
| Before (lazy loading) | 6 | 2 | 4 |
| After (one join) | 4 | 2 | 2 |

The 2 app queries after the change are the join for the queue (1) and the services list for the filter dropdown (1). Before, the queue cost one query plus one lookup per ticket for its user and service.

### Row-count check

| Check | Result |
| --- | --- |
| `SELECT count(*) FROM tickets WHERE status IN ('waiting', 'called');` in psql | 3 |
| Rows shown on the dashboard | 3 |
| Match? | Yes |