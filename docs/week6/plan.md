# Week 6 plan: queries and API

## 1a. The questions TrimLine asks

| Question | Who asks | Requirement | Kind of query |
| --- | --- | --- | --- |
| Who is waiting, with their name and service? | Barber (Mang Rey) | FR-04 | JOIN of three tables |
| What number am I, out of how many? | Customer (Migo) | FR-02 | Window function |
| How many joined, were served, no-show or left each day? | Barber | FR-08 | Aggregate with FILTER, in a CTE |
| Which services had tickets today, including ones with none? | Barber | FR-07 | LEFT JOIN with GROUP BY |
| Who has waited longer than average? | Barber | FR-04 | Scalar subquery |
| How many no-shows did each barber have? | Barber (Mang Rey) | FR-08 | LEFT JOIN with GROUP BY and HAVING |
| Which ticket does each service call next, without two barbers getting the same one? | Barber | FR-04, NFR-02 | Row lock (FOR UPDATE SKIP LOCKED) |

## 1b. API endpoints

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| `GET /api/v1/services` | List active services | 200 | | FR-01 |
| `GET /api/v1/barbers` | List active barbers | 200 | | FR-08 |
| `GET /api/v1/tickets?status=waiting` | List tickets, filtered and paged | 200 | 400 | FR-04 |
| `POST /api/v1/tickets` | Join the queue | 201 | 400, 422 | FR-01 |
| `GET /api/v1/tickets/{id}` | One ticket with its position | 200 | 404 | FR-02 |
| `PATCH /api/v1/tickets/{id}` | Change status (call, serve, no-show, leave) | 200 | 404, 409, 422 | FR-03, FR-05 |
| `DELETE /api/v1/tickets/{id}` | Remove a mistaken ticket | 204 | 404 | FR-05 |
| `POST /api/v1/services/{id}/call-next` | Call the oldest waiting ticket for a service, optionally assigning a barber (`barber_id`) | 200 | 404, 409, 422 | FR-04, NFR-02 |