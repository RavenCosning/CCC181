# TrimLine Week 6: Advanced Queries and a REST API

## 1. Title details

| | |
| --- | --- |
| **App** | TrimLine |
| **Setting** | A walk-in barbershop with several barbers. Customers join a queue from their phone, and the barbers call, serve or skip them from a staff dashboard. |
| **Name** | Raven Cosning |
| **Student ID** | 20240598 |
| **Section** | CS3B |
| **Date** | 1 December 2026 |
| **Pull request** | https://github.com/RavenCosning/CCC181/pull/4 |
| **Issue** | #3, branch `feature/week6-api` |

## 2. Plan

Before writing code I listed the questions my app has to answer and the API endpoints it would offer, and linked each one to a requirement ID. The full plan is in [plan.md](plan.md), and the API is documented in [docs/api.md](../api.md).

- **Questions:** who is waiting (join), what number am I (window function), daily totals (CTE with FILTER), tickets per service today (LEFT JOIN), who has waited longer than average (subquery), no-shows per barber (my staff persona's report), and which ticket is called next without two barbers getting the same one (row lock).
- **API:** nine endpoints under `/api/v1`. Barbers are my setting's own resource: a list endpoint and a PATCH that switches a barber on or off.

## 3. Queries

All queries are in `queries.py`, written with `text()` and named parameters, with no f-strings. The SQL, notes and checks are also in [queries.md](queries.md).

### 3.1 Staff dashboard: a three-table join (FR-04)

```sql
SELECT t.id, u.name AS person, s.name AS service, t.status, t.created_at
FROM tickets t
JOIN users u    ON u.id = t.user_id
JOIN services s ON s.id = t.service_id
WHERE t.status IN ('waiting', 'called')
  AND (CAST(:service_id AS integer) IS NULL OR t.service_id = :service_id)
ORDER BY t.created_at, t.id
```

The dashboard now gets names and services in one query. Before, each row triggered extra lookups: the page used 4 app queries, and now it uses 2 (the join, and the service list for the filter dropdown). Both counts include 2 connection-setup queries that SQLAlchemy runs on the first request.

![Staff dashboard](screenshots/dashboard.png)

### 3.2 Position in line: a window function (FR-02)

```sql
WITH line AS (
    SELECT id,
           ROW_NUMBER() OVER (PARTITION BY service_id ORDER BY created_at, id) AS position,
           COUNT(*)     OVER (PARTITION BY service_id)                         AS in_line
    FROM tickets
    WHERE status = 'waiting'
)
SELECT position, in_line FROM line WHERE id = :ticket_id
```

Each service has its own line, and `id` breaks ties between tickets created at the same moment. The CTE is needed because `WHERE` runs before window functions, so filtering by ticket in the same query would always give number 1.

![My place](screenshots/my-place.png)

### 3.3 Reports page (FR-07, FR-08)

**Daily summary** uses a CTE and `COUNT(*) FILTER (WHERE ...)`, grouped by Manila date.

```sql
WITH daily AS (
    SELECT (created_at AT TIME ZONE 'Asia/Manila')::date AS day,
           COUNT(*)                                     AS joined,
           COUNT(*) FILTER (WHERE status = 'served')    AS served,
           COUNT(*) FILTER (WHERE status = 'no-show')   AS no_show,
           COUNT(*) FILTER (WHERE status = 'left')      AS left_queue
    FROM tickets
    GROUP BY 1
)
SELECT day, joined, served, no_show, left_queue,
       ROUND(100.0 * served / joined, 1) AS served_pct
FROM daily
ORDER BY day DESC
LIMIT 7
```

**Today by service** uses a LEFT JOIN, with the date condition in `ON`, so a service with no tickets still appears with 0.

```sql
SELECT s.name, COUNT(t.id) AS tickets, AVG(t.called_at - t.created_at) AS avg_wait
FROM services s
LEFT JOIN tickets t
       ON t.service_id = s.id
      AND (t.created_at AT TIME ZONE 'Asia/Manila')::date
          = (now() AT TIME ZONE 'Asia/Manila')::date
GROUP BY s.name
ORDER BY tickets DESC, s.name
```

**No-shows per barber** is the report my staff persona, Mang Rey, wants (FR-08). It is a LEFT JOIN with GROUP BY, so barbers with no no-shows show 0.

```sql
SELECT b.name, COUNT(t.id) AS no_shows
FROM barbers b
LEFT JOIN tickets t
       ON t.barber_id = b.id
      AND t.status = 'no-show'
      AND t.called_at >= now() - interval '7 days'
WHERE b.active
GROUP BY b.name
ORDER BY no_shows DESC, b.name
```

![Reports page](screenshots/reports.png)

### 3.4 Subquery: waiting longer than average (FR-04)

A scalar subquery in the dashboard query compares how long each waiting ticket has been waiting with the average for all waiting tickets. `COALESCE` turns the NULL that called tickets would give into `false`.

```sql
COALESCE(
    t.status = 'waiting'
    AND now() - t.created_at >
        (SELECT AVG(now() - w.created_at)
         FROM tickets w
         WHERE w.status = 'waiting'),
    false) AS long_wait
```

Tickets above the average show a red "Waiting longer than average" badge on the dashboard (visible in the screenshot in 3.1). This differs from the handout's example, which compares with the average of past waits for called tickets. I used the average of the tickets that are waiting right now, so the badge also works on a fresh database.

## 4. Correctness

I emptied the `tickets` table, created five tickets today through my own API, and worked out the expected numbers on paper before opening the Reports page.

| Ticket | Service | Final status |
| --- | --- | --- |
| 4 | Haircut | served |
| 5 | Shave | served |
| 6 | Haircut | left |
| 7 | Haircut | waiting |
| 8 | Shave | waiting |

| Query | Expected (by hand) | Actual | Match? |
| --- | --- | --- | --- |
| Daily summary, today | joined 5, served 2, no-show 0, left 1, 40.0% | joined 5, served 2, no-show 0, left 1, 40.0% | Yes |
| Today by service | Haircut 3, Shave 2, Haircut + shave 0 | Haircut 3, Shave 2, Haircut + shave 0 | Yes |

The "Haircut + shave" row with 0 tickets also shows the LEFT JOIN keeping an empty service. I also cross-checked the daily counts with a separate query in psql, and they matched the page.

## 5. Concurrency

The full test is in [concurrency.md](concurrency.md). I used two psql sessions, A and B, in separate terminals.

**With `FOR UPDATE`:** session A selected the oldest waiting ticket (2) and kept its transaction open. Session B ran the same query and hung with no output. When A committed, B continued and also returned ticket 2, because A never changed the ticket's status. The lock only makes B wait, so both ended up with the same ticket.

**With `FOR UPDATE SKIP LOCKED`:** I ran my real `CALL_NEXT` statement from `queries.py` in both sessions. A got ticket 4 and did not commit. B got ticket 5 immediately, without waiting, because it skipped the row A had locked. So two barbers pressing Call next at the same moment get different tickets.

**The app:** the web Call next and `POST /api/v1/services/{id}/call-next` both run the same single `UPDATE` statement. Its inner `SELECT` uses `FOR UPDATE SKIP LOCKED LIMIT 1`, and the barber who made the call is saved in the same statement. This is the same lock that `with_for_update(skip_locked=True)` adds in SQLAlchemy, written as SQL.

**A second race in my setting:** a customer can press Leave at the same moment a barber presses Call on the same ticket. Those two routes check the status and then write it, without a lock, so the last write wins. The state rule (a waiting ticket can go to called or left) blocks impossible changes but does not make the check and the write one step. I have not fixed it. A fix would load the ticket with `with_for_update()` in those two routes.

## 6. Performance

The full output is in [performance.md](performance.md). I added 200,000 test tickets (50 test users, 90 days, random services and statuses) to my development database, ran `ANALYZE`, and measured the query behind the waiting line:

```sql
EXPLAIN ANALYZE
SELECT id FROM tickets
WHERE service_id = 2 AND status = 'waiting'
ORDER BY created_at, id;
```

**Before (no index):**

```
 Sort  (cost=4901.30..4918.21 rows=6763 width=12) (actual time=17.239..17.527 rows=6826 loops=1)
   ->  Seq Scan on tickets  (cost=0.00..4471.06 rows=6763 width=12) (actual time=0.020..15.806 rows=6826 loops=1)
         Filter: ((service_id = 2) AND ((status)::text = 'waiting'::text))
         Rows Removed by Filter: 193178
 Planning Time: 0.193 ms
 Execution Time: 17.922 ms
```

I added three indexes in a migration (`cab7195a4b82_add_ticket_indexes.py`): `ix_tickets_user_id` for the join, `ix_tickets_created_at` for the reports, and `ix_tickets_waiting`, which is partial (only waiting rows) and composite (`service_id`, then `created_at`). I checked in psql that the partial index kept its `WHERE ((status)::text = 'waiting'::text)`.

**After:**

```
 Sort  (cost=2163.39..2180.30 rows=6763 width=12) (actual time=4.465..4.892 rows=6826 loops=1)
   ->  Bitmap Heap Scan on tickets  (cost=160.70..1733.15 rows=6763 width=12) (actual time=0.489..3.137 rows=6826 loops=1)
         ->  Bitmap Index Scan on ix_tickets_waiting  (cost=0.00..159.01 rows=6763 width=0) (actual time=0.360..0.361 rows=6826 loops=1)
               Index Cond: (service_id = 2)
 Planning Time: 0.364 ms
 Execution Time: 5.293 ms
```

| | Before | After |
| --- | --- | --- |
| How rows are found | Seq Scan: 200,000 rows read, 193,178 thrown away | Bitmap Index Scan on `ix_tickets_waiting` |
| Estimated cost | 4,901 | 2,163 |
| Execution time | 17.922 ms | 5.293 ms |

PostgreSQL now finds the waiting tickets of one service through the index instead of reading the whole table, which made the query about 3.4 times faster. A Sort step remains because the planner chose a bitmap scan, which does not return rows in order. After the test I rebuilt the database with `docker compose down -v`, `db upgrade` and `seed`, and the migrations ran cleanly from scratch.

## 7. API

Full documentation, with an example success and error response for every endpoint, is in [docs/api.md](../api.md). Every error uses one JSON shape: `{"title": ..., "status": ..., "errors": {...}}`.

| Method and path | Purpose | Success | Errors |
| --- | --- | --- | --- |
| `GET /api/v1/services` | List active services | 200 | |
| `GET /api/v1/barbers` | List active barbers | 200 | |
| `PATCH /api/v1/barbers/{id}` | Switch a barber on or off | 200 | 404, 422 |
| `GET /api/v1/tickets` | List tickets (filtered, limited, stable order) | 200 | 400 |
| `POST /api/v1/tickets` | Join the queue | 201 | 400, 422 |
| `GET /api/v1/tickets/{id}` | One ticket with its position | 200 | 404 |
| `PATCH /api/v1/tickets/{id}` | Change the status (follows allowed changes) | 200 | 404, 409, 422 |
| `DELETE /api/v1/tickets/{id}` | Remove a ticket | 204 | 404 |
| `POST /api/v1/services/{id}/call-next` | Call the oldest waiting ticket, optionally as a barber | 200 | 404, 409, 422 |

A success response (`GET /api/v1/tickets?status=waiting`, 200):

![API success](screenshots/api-success.png)

An error response (`POST /api/v1/tickets` with an invalid email and service, 422):

![API error](screenshots/api-error.png)

## 8. Tests

The Postman collection is committed as [trimline.postman_collection.json](trimline.postman_collection.json). It has 25 requests and 51 tests: a success and at least one failure for every endpoint, covering 200, 201, 204, 400, 404, 405, 409 and 422. Each test checks the status code and the response body, and every error is checked for the standard shape. The Collection Runner result on an empty database:

![Postman Collection Runner](screenshots/postman-run.png)

## 9. Reflection
The hardest part of this activity was managing my time rather than any particular query. It coincided with exam week, making it difficult to balance the activity with other tasks and study sessions. I had to work through each step carefully and verify the results before proceeding. The hand-check using five tickets was particularly important because it helped me confirm that the reports were producing the expected results.

On the technical side, the two-terminal lock test was the most instructive. It demonstrated how plain FOR UPDATE causes the second barber to wait but can still result in both barbers receiving the same ticket, whereas SKIP LOCKED allows them to process different tickets. I also encountered setup issues, particularly Docker not running, which caused the pages to load indefinitely and added to the time required to complete the activity.

Before integrating the API with the Flutter app, I would improve its security by protecting the staff endpoints. Currently, anyone who knows the URL can call PATCH, DELETE, and call-next because the staff dashboard does not yet have authentication. I would keep customer endpoints such as joining the queue and checking one's position publicly accessible while restricting staff operations to authorized users. I would also address the Leave-versus-Call race condition discussed in Section 5 and optimize position calculations by retrieving them in a single query instead of executing a separate position query for every ticket in GET /tickets.

The remaining limitations are the placeholder names used for barbers other than Mang Rey, the customer-facing estimated wait time (FR-07) being available only through the staff report, and the web Call next function selecting the oldest ticket across all services when no service is specified.

## 10. Declaration
I used Claude, an AI assistant from Anthropic, as a supplementary tool throughout the activity, particularly for guidance, code suggestions, debugging, and documentation. I also consulted the Week 5 and Week 6 lecture notes, the activity handout, and the official documentation for PostgreSQL, Flask, Flask-SQLAlchemy, and Postman.

I was responsible for implementing and running the provided solutions, troubleshooting setup and execution issues, testing the queries in psql, performing the hand-check and concurrency tests, and verifying the resulting outputs. AI assistance was used during development, while I reviewed and tested the implementation to ensure that it met the activity requirements.