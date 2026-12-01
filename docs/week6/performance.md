# Week 6 performance: an index for the waiting line

## Test data

I generated realistic data in my development database with `docs/week6/performance-data.sql`: 50 test users and 200,000 tickets spread over 90 days and all services, with statuses chosen at random. About 6,800 of them were waiting for the service I tested (service 2), so the waiting line was large. I ran `ANALYZE tickets;` so PostgreSQL planned with fresh statistics. After the test I rebuilt the database from my migrations.

## The query

This is the query behind the waiting line for one service. It is the same shape as the position query and the dashboard.

```sql
EXPLAIN ANALYZE
SELECT id FROM tickets
WHERE service_id = 2 AND status = 'waiting'
ORDER BY created_at, id;
```

## Before: no index

```
 Sort  (cost=4901.30..4918.21 rows=6763 width=12) (actual time=17.239..17.527 rows=6826 loops=1)
   Sort Key: created_at, id
   Sort Method: quicksort  Memory: 406kB
   ->  Seq Scan on tickets  (cost=0.00..4471.06 rows=6763 width=12) (actual time=0.020..15.806 rows=6826 loops=1)
         Filter: ((service_id = 2) AND ((status)::text = 'waiting'::text))
         Rows Removed by Filter: 193178
 Planning Time: 0.193 ms
 Execution Time: 17.922 ms
(8 rows)
```

## The indexes (migration `cab7195a4b82_add_ticket_indexes.py`)

| Index | For which query | Why this shape |
| --- | --- | --- |
| `ix_tickets_user_id` | Joining tickets to users | Foreign keys are not indexed automatically |
| `ix_tickets_waiting` | The waiting line per service, and position in line | Partial (only rows with status `waiting`, so it stays small) and composite (`service_id` first for the equality, then `created_at` for the order) |
| `ix_tickets_created_at` | The daily summary and the reports | A range or grouping on a date |

I checked the definitions in psql: `ix_tickets_waiting` is `USING btree (service_id, created_at) WHERE ((status)::text = 'waiting'::text)`.

## After: with the indexes

```
 Sort  (cost=2163.39..2180.30 rows=6763 width=12) (actual time=4.465..4.892 rows=6826 loops=1)
   Sort Key: created_at, id
   Sort Method: quicksort  Memory: 406kB
   ->  Bitmap Heap Scan on tickets  (cost=160.70..1733.15 rows=6763 width=12) (actual time=0.489..3.137 rows=6826 loops=1)
         Recheck Cond: ((service_id = 2) AND ((status)::text = 'waiting'::text))
         Heap Blocks: exact=1458
         ->  Bitmap Index Scan on ix_tickets_waiting  (cost=0.00..159.01 rows=6763 width=0) (actual time=0.360..0.361 rows=6826 loops=1)
               Index Cond: (service_id = 2)
 Planning Time: 0.364 ms
 Execution Time: 5.293 ms
(10 rows)
```

## Comparison

| | Before | After |
| --- | --- | --- |
| How rows are found | Seq Scan: all 200,000 rows read, 193,178 thrown away | Bitmap Index Scan on `ix_tickets_waiting`, then only the matching table pages |
| Estimated cost | 4,901 | 2,163 |
| Execution time | 17.922 ms | 5.293 ms |

PostgreSQL now uses `ix_tickets_waiting` to find the 6,826 waiting tickets of this service instead of reading the whole table, which made the query about 3.4 times faster. A Sort step is still there, because the planner chose a bitmap scan, which does not return rows in order. With a smaller waiting line the planner can use a plain index scan, which is already in the order of the index. The gain would also grow with a larger table, because the sequential scan reads every row and the index does not.

Indexes are not free. Each one takes disk space and makes every `INSERT` and `UPDATE` on `tickets` a little slower. That is why `ix_tickets_waiting` is partial: it only holds waiting rows, which are a small part of the table.