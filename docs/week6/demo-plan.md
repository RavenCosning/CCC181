# Week 6 demo plan: initial presentation (December 2)

**App:** TrimLine, a walk-in queue for a barbershop with several barbers.
**Length:** 7 minutes.

## Plan

| Time | Part | What I will show |
| --- | --- | --- |
| 1 min | **Problem** | Migo does not want to sit and guard his place in line, and Mang Rey wants to know who is next and who did not show up. My MVP: join a queue, see my place, call and serve as staff, with data that survives a restart. |
| 2 min | **User flow** | On a phone-width screen: join the queue at `/join`, open My place ("You are number 2 of 2 in line"). As staff: choose Mang Rey under "Barber on duty", press Call, then Serve, and watch My place change to "You're next!". Then mark one ticket as no-show. |
| 1 min | **Data** | The ERD, a row in psql (`SELECT t.id, t.status, b.name FROM tickets t LEFT JOIN barbers b ON b.id = t.barber_id;`), and the Reports page: last 7 days, today by service, and no-shows per barber for Mang Rey. |
| 2 min | **API** | Run the Postman collection (25 requests, 51 tests, all passing). Then send one request that must fail: `PATCH /api/v1/tickets/{id}` with `{"status": "waiting"}` on a served ticket, which returns 409. |
| 1 min | **Code** | The `CALL_NEXT` query in `queries.py`: the `FOR UPDATE SKIP LOCKED` that keeps two barbers from getting the same ticket. |

## Failure plan

Before my turn:
1. Start Docker Desktop and wait until `docker compose ps` shows `trimline-db` as healthy.
2. Run `python -m flask --app app seed` (it only adds what is missing) and start the app with `python -m flask --app app run --debug --port 5001`. Port 5000 is stuck on my laptop, so the Postman `base_url` is `http://127.0.0.1:5001`.
3. Create 2 or 3 waiting tickets, so there is something to call. Mark one as served earlier today so the Reports page has data.
4. Open these tabs: `/join`, `/staff`, `/staff/reports`, Postman with the collection imported, and psql.

If the network or Docker fails, I use these saved screenshots: the Postman results (51 passed), the Reports page, the two psql windows from the concurrency test, and the two `EXPLAIN ANALYZE` plans.

## Questions I expect, and my answers

**Why these tables and keys? What happens on delete?**
Four tables: users, services, barbers and tickets. A ticket points to its user, its service and, once called, its barber. Deleting a user or a service that has tickets is blocked (`RESTRICT`), so no ticket loses its history. Deleting a barber keeps the tickets and clears the barber (`SET NULL`).

**Walk me through the dashboard join.**
It joins `tickets` to `users` and `services` in one query, so the dashboard gets name, service and status together. Before, each row triggered extra lookups: 4 app queries for the page. Now it takes 2: the join, and the service list for the filter.

**Where is your index used?**
`ix_tickets_waiting` covers `service_id` and `created_at`, only for rows with status `waiting`. With 200,000 test tickets, the waiting-line query went from a sequential scan at 17.9 ms to an index scan at 5.3 ms.

**What if two users do this at the same moment?**
Call next locks the ticket it picks with `FOR UPDATE SKIP LOCKED`. In my two-window test, the first window got ticket 4 while holding the lock, and the second window got ticket 5 immediately, so they never got the same ticket.

**Why this status code? Why PATCH and not PUT?**
422 means the JSON was readable but a value is wrong, 400 means the request itself could not be read, and 409 means the request is valid but not allowed in the ticket's current state, such as moving a served ticket back to waiting. PATCH changes only the field I send (the status), while PUT would replace the whole ticket.

**What stops bad data if someone skips your form?**
The server validates every request in `api.py` and in the web routes, and the database has its own checks (`ck_tickets_status` allows only the five statuses). So bad data is stopped in three places: the browser, Flask and PostgreSQL.

**Show the issue, branch and pull request.**
Issue #3, branch `feature/week6-api`, and a commit for each part of the activity.