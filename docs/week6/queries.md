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


## Part 3: Position in line (window function)

**Query** (`queries.py`, `POSITION`): numbers the waiting tickets of one service with `ROW_NUMBER()`, and counts them with `COUNT(*) OVER`. Both use `PARTITION BY service_id`, so each service has its own line. This replaced the old "people ahead" count query.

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

**Serves:** FR-02 (the customer sees "You are number 2 of 2 in line").

**Check:** Tickets #3 and #5 were both waiting for "Haircut + shave". Ticket #5 showed "number 2 of 2". After ticket #3 was served, My place updated by itself within 10 seconds to "You're next!".

## Part 4: Reports page

**Daily summary** (`DAILY_SUMMARY`): a CTE counts tickets per day with `COUNT(*) FILTER (WHERE ...)`, then the outer query adds the served percentage. Days are taken in Asia/Manila time.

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

**Today by service** (`SERVICES_TODAY`): a `LEFT JOIN` from `services` to today's tickets, so a service with no tickets still appears with 0. A plain `JOIN` would drop it.

```sql
SELECT s.name,
       COUNT(t.id) AS tickets,
       AVG(t.called_at - t.created_at) AS avg_wait
FROM services s
LEFT JOIN tickets t
       ON t.service_id = s.id
      AND (t.created_at AT TIME ZONE 'Asia/Manila')::date
          = (now() AT TIME ZONE 'Asia/Manila')::date
GROUP BY s.name
ORDER BY tickets DESC, s.name
```

**Serves:** FR-07 (average wait per service) and FR-08 (reporting for the barber).

**Check:** I ran the daily counts by hand in psql and compared them with the report.

| Day | Joined | Served | psql matches the page? |
| --- | --- | --- | --- |
| 2026-11-29 | 3 | 1 | Yes |
| 2026-11-04 | 1 | 0 | Yes |

The "Today by service" table showed 0 tickets for every service. That is correct, because all the tickets are from earlier days, and it shows the `LEFT JOIN` keeping empty services.


**Waiting longer than average** (`WAITING_LIST`, scalar subquery): the dashboard query gets one extra column, `long_wait`. A subquery computes the average time all waiting tickets have been waiting, and each waiting ticket is compared with it. `COALESCE` turns the NULL for called tickets into `false`.

```sql
COALESCE(
    t.status = 'waiting'
    AND now() - t.created_at >
        (SELECT AVG(now() - w.created_at)
         FROM tickets w
         WHERE w.status = 'waiting'),
    false) AS long_wait
```

**Serves:** FR-04 (the barber sees who has waited the longest).

**Check:** Tickets #4 (Shave) and #5 (Haircut + shave) were both waiting, and #4 is older. The dashboard showed the red badge on #4 only, so the older ticket is above the average and the newer one is below it.


## Part 5: Safe "Call next"

**Query** (`queries.py`, `CALL_NEXT`): one `UPDATE` statement picks the oldest waiting ticket and calls it. The inner `SELECT` uses `FOR UPDATE SKIP LOCKED`, which locks the chosen row and makes any other session skip locked rows. The same statement saves which barber made the call.

```sql
UPDATE tickets
SET status = 'called',
    called_at = now(),
    barber_id = :barber_id
WHERE id = (
    SELECT id
    FROM tickets
    WHERE status = 'waiting'
      AND (CAST(:service_id AS integer) IS NULL OR service_id = :service_id)
    ORDER BY created_at, id
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
RETURNING id
```

**Why:** the old version read the oldest waiting ticket and updated it in two steps. If two barbers pressed Call next at the same moment, both could read the same ticket before either saved. With the lock, the second barber skips the locked ticket and gets the next one. This serves NFR-02 (two people never get the same ticket) and FR-04.

**Check in the app:** I chose Mang Rey under "Barber on duty" and pressed Call next. Ticket #4 (the oldest waiting) was called, and psql showed `4 | called | Mang Rey`.

**Two-session proof:** I set ticket #4 back to waiting, then opened two psql sessions.

| Step | Session | What I ran | Result |
| --- | --- | --- | --- |
| 1 | A | `BEGIN;` then the call-next `UPDATE` for Mang Rey, not committed | returned ticket **4** |
| 2 | B | `BEGIN;` then the same `UPDATE` for Barber 2 | returned ticket **5** immediately |
| 3 | B | `COMMIT;` | ticket 5 saved as called by Barber 2 |

While session A still held the lock on ticket 4, session B did not wait and did not get ticket 4. It skipped the locked row and took ticket 5. Session A ended without its change being saved, so the final check showed ticket 4 back at `waiting` with no barber, and ticket 5 `called` by Barber 2.


**No-shows per barber** (`BARBER_NO_SHOWS`): a `LEFT JOIN` from `barbers` to their no-show tickets in the last 7 days, grouped by barber. The `LEFT JOIN` keeps barbers with no no-shows, so they appear with 0 instead of disappearing.

```sql
SELECT b.name,
       COUNT(t.id) AS no_shows
FROM barbers b
LEFT JOIN tickets t
       ON t.barber_id = b.id
      AND t.status = 'no-show'
      AND t.called_at >= now() - interval '7 days'
WHERE b.active
GROUP BY b.name
ORDER BY no_shows DESC, b.name
```

**Serves:** FR-08 (Mang Rey sees no-shows per barber).

**Check:** All four barbers showed 0. I marked ticket #5 (called by Barber 2) as a no-show, and the report then showed Barber 2 with 1 and the other three with 0.


## Part 4e: Hand-check of the report numbers

A query that returns plausible numbers is not necessarily correct, so I checked the reports on a dataset small enough to count by hand. I emptied the `tickets` table and created five tickets today through my own API: tickets 4 and 5 for Haircut and Shave (one each, then served), ticket 6 for Haircut (left), and tickets 7 and 8 left waiting (Haircut and Shave).

| Ticket | Service | Final status |
| --- | --- | --- |
| 4 | Haircut | served |
| 5 | Shave | served |
| 6 | Haircut | left |
| 7 | Haircut | waiting |
| 8 | Shave | waiting |

I worked out the expected numbers on paper first, then compared them with the Reports page.

| Query | Expected (by hand) | Actual | Match? |
| --- | --- | --- | --- |
| Daily summary, today | joined 5, served 2, no-show 0, left 1, served 40.0% | joined 5, served 2, no-show 0, left 1, served 40.0% | Yes |
| Today by service | Haircut 3, Shave 2, Haircut + shave 0 | Haircut 3, Shave 2, Haircut + shave 0 | Yes |
| Average wait by service | Close to 0 min, because every ticket was called right after it was created | 0 min for Haircut and Shave, a dash for Haircut + shave (no called tickets) | Yes |

The "Haircut + shave 0" row also confirms the `LEFT JOIN`: a service with no tickets today still appears, with 0 tickets and a dash instead of an average.