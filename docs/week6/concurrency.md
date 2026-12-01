# Week 6 concurrency: calling the next ticket safely

## The race

Call next must pick the oldest waiting ticket for a service and mark it called. If two barbers press it at the same moment, a version that first reads the ticket and then updates it can give both barbers the same customer, and the next customer is skipped. I tested what the database does with two psql sessions, A and B, each in its own terminal.

## Test 1: `FOR UPDATE`

I made two tickets wait for service 1 (ids 2 and 3), then ran this in both sessions:

```sql
BEGIN;
SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting'
ORDER BY created_at, id LIMIT 1 FOR UPDATE;
```

| Step | Session | Result |
| --- | --- | --- |
| 1 | A | Returned ticket **2** immediately, and kept its transaction open |
| 2 | B | **Hung**: no output, because ticket 2 was locked by A |
| 3 | A | `COMMIT;` |
| 4 | B | Continued at once and also returned ticket **2** |

```
 id 
----
  2
(1 row)
```

B was stopped from reading while A held the lock, so nothing was lost mid-transaction. But `FOR UPDATE` only makes B wait. A never changed the ticket's status, so it was still waiting when B's turn came, and both sessions ended up with the same ticket.

## Test 2: `FOR UPDATE SKIP LOCKED`, with the real statement

I reset ticket 4 to waiting (ticket 5 was also waiting), then ran my real `CALL_NEXT` statement from `queries.py` in both sessions, with a different barber in each:

```sql
BEGIN;
UPDATE tickets SET status = 'called', called_at = now(),
       barber_id = (SELECT id FROM barbers WHERE name = 'Mang Rey')
WHERE id = (SELECT id FROM tickets WHERE status = 'waiting'
            ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING id;
```

| Step | Session | Barber | Result |
| --- | --- | --- | --- |
| 1 | A | Mang Rey | Returned ticket **4**, not committed |
| 2 | B | Barber 2 | Returned ticket **5 immediately**, without waiting |
| 3 | B | | `COMMIT;` |

```
-- session A                -- session B
 id                          id 
----                        ----
  4                           5
(1 row)                     (1 row)
UPDATE 1                    UPDATE 1
```

While A still held the lock on ticket 4, B skipped it and took ticket 5. Session A ended without a successful commit, so its change was rolled back: ticket 4 went back to `waiting` with no barber, and ticket 5 stayed `called` by Barber 2.

## How the app prevents it

The race is in "Call next" (the web page and `POST /api/v1/services/{id}/call-next`). Both use the same single `UPDATE` in `queries.py`. Its inner `SELECT` uses `FOR UPDATE SKIP LOCKED LIMIT 1`, so a ticket that another barber is calling right now is skipped, and the lock is released when the statement is committed. The update and the barber's name are written in the same statement.

## A second race in my setting, and its limit

A customer can press **Leave** at the same moment a barber presses **Call** on that ticket. My web `leave` route and my API `PATCH` check the ticket's status first and then write the new status, without a lock. If the two requests overlap, the last write wins and the ticket may end up `called` or `left` depending on timing. The state-machine check (`waiting` can go to `called` or `left`) stops a change from an impossible status, but it does not make the check and the write one atomic step. For a queue of this size the window is a few milliseconds, but a fix would use `with_for_update()` when loading the ticket in those two routes. I have not done that yet.