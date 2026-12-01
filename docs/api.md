# TrimLine API

A JSON API for the TrimLine queue app. All paths start with `/api/v1`. In development the base URL is `http://127.0.0.1:5000` (I ran it on port 5001 while testing).

## Conventions

- Requests with a body send JSON with `Content-Type: application/json`. Responses are JSON, except `204 No Content`.
- Ticket statuses: `waiting`, `called`, `served`, `no-show`, `left`.
- Allowed status changes through `PATCH /tickets/{id}`:

| From | To |
| --- | --- |
| `waiting` | `called`, `left` |
| `called` | `served`, `no-show`, `waiting` |
| `served`, `no-show`, `left` | nothing (final) |

### Error format

Every error uses the same shape. `errors` appears only for validation problems and names each bad field.

```json
{
  "title": "Invalid ticket.",
  "status": 422,
  "errors": {
    "email": "Enter a valid email address.",
    "service_id": "No such service."
  }
}
```

### Status codes

| Code | Meaning here |
| --- | --- |
| 200 | OK |
| 201 | Created (a `Location` header points to the new ticket) |
| 204 | Deleted, no body |
| 400 | The request itself is wrong: the body is not a JSON object, or a query parameter is unknown |
| 404 | No such ticket, barber or service, or no such URL |
| 405 | Wrong method for that URL |
| 409 | The request is valid but conflicts with the current state: a blocked status change, or nobody is waiting |
| 422 | The JSON is readable but a field is invalid |
| 500 | Server error (the message is generic, details are logged) |

### The ticket object

```json
{
  "id": 7,
  "status": "waiting",
  "service_id": 1,
  "service": "Haircut",
  "barber": null,
  "position": 2,
  "in_line": 3,
  "created_at": "2026-12-01T05:52:38.120000+00:00",
  "called_at": null
}
```

`position` and `in_line` are filled only while the ticket is `waiting` (number 2 of 3); otherwise they are `null`. `barber` is the name of the barber who called the ticket, or `null`.

## Endpoints

### Services

#### `GET /api/v1/services`

Lists the active services. **200**

```json
[
  {"id": 1, "name": "Haircut", "avg_minutes": 15},
  {"id": 3, "name": "Haircut + shave", "avg_minutes": 25},
  {"id": 2, "name": "Shave", "avg_minutes": 10}
]
```

### Barbers

#### `GET /api/v1/barbers`

Lists the active barbers. **200**

```json
[
  {"id": 2, "name": "Barber 2", "active": true},
  {"id": 1, "name": "Mang Rey", "active": true}
]
```

#### `PATCH /api/v1/barbers/{id}`

Switches a barber on or off.

Request body: `{"active": false}` (`active` must be `true` or `false`)

| Code | When |
| --- | --- |
| 200 | Returns the updated barber |
| 404 | No barber with that id |
| 422 | `active` is missing or not a boolean |

### Tickets

#### `GET /api/v1/tickets`

Lists tickets, oldest first, as a page.

| Query parameter | Default | Notes |
| --- | --- | --- |
| `status` | `waiting` | One of the five statuses |
| `service_id` | none | Only tickets for this service |
| `limit` | 20 | 1 to 100 |
| `offset` | 0 | How many tickets to skip |

| Code | When |
| --- | --- |
| 200 | Returns a page |
| 400 | Unknown `status` |

```json
{
  "items": [ { "id": 7, "status": "waiting", "...": "..." } ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

`total` counts all tickets that match, not only the ones on this page.

#### `POST /api/v1/tickets`

Joins the queue. If the email already has a user, that user is reused.

Request body:

```json
{"name": "Migo", "email": "migo@example.com", "service_id": 1}
```

| Code | When |
| --- | --- |
| 201 | Returns the new ticket, with a `Location` header |
| 400 | The body is not a JSON object |
| 422 | `name` is empty or over 80 characters, `email` has no `@`, or `service_id` is missing or not an active service |
| 409 | The ticket could not be saved, try again |

#### `GET /api/v1/tickets/{id}`

Returns one ticket, including its position in line.

| Code | When |
| --- | --- |
| 200 | Returns the ticket |
| 404 | No ticket with that id |

#### `PATCH /api/v1/tickets/{id}`

Changes the status, following the table in Conventions. When the new status is `called`, an optional `barber_id` records who called it.

Request body: `{"status": "called", "barber_id": 1}`

| Code | When |
| --- | --- |
| 200 | Returns the updated ticket |
| 404 | No ticket with that id |
| 409 | The change is not allowed from the current status, such as `served` to `waiting` |
| 422 | `status` is missing or unknown, or `barber_id` is not an active barber |

#### `DELETE /api/v1/tickets/{id}`

Removes a ticket, for example one created by mistake.

| Code | When |
| --- | --- |
| 204 | Deleted, empty body |
| 404 | No ticket with that id |

### Calling the next customer

#### `POST /api/v1/services/{id}/call-next`

Calls the oldest waiting ticket for the service. The database locks the ticket while it picks it (`FOR UPDATE SKIP LOCKED`), so two barbers calling at the same moment get different tickets.

Request body (optional): `{"barber_id": 1}`

| Code | When |
| --- | --- |
| 200 | Returns the ticket, now `called` |
| 404 | No service with that id |
| 409 | Nobody is waiting for this service |
| 422 | `barber_id` is not an active barber |

## How it is tested

The Postman collection `docs/week6/trimline.postman_collection.json` runs 25 requests with 51 tests: a success and at least one failure for every endpoint, covering 200, 201, 204, 400, 404, 405, 409 and 422. It also checks that every error uses the format above. To run it, import the file, set `base_url`, and use the Collection Runner. The database needs to be seeded and have no other waiting tickets for service 1.

## Example calls

Join the queue:

```
curl -X POST http://127.0.0.1:5000/api/v1/tickets -H "Content-Type: application/json" -d "{\"name\": \"Migo\", \"email\": \"migo@example.com\", \"service_id\": 1}"
```

Call the next customer for Haircut as Mang Rey:

```
curl -X POST http://127.0.0.1:5000/api/v1/services/1/call-next -H "Content-Type: application/json" -d "{\"barber_id\": 1}"
```