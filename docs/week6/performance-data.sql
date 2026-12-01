INSERT INTO users (name, email)
SELECT 'Test ' || n, 'test' || n || '@example.com'
FROM generate_series(1, 50) AS n
ON CONFLICT (email) DO NOTHING;

INSERT INTO tickets (user_id, service_id, status, created_at)
SELECT u.ids[1 + floor(random() * array_length(u.ids, 1))::int],
       s.ids[1 + floor(random() * array_length(s.ids, 1))::int],
       (ARRAY['waiting', 'served', 'served', 'served', 'served', 'served',
              'served', 'no-show', 'left', 'left'])[1 + floor(random() * 10)::int],
       now() - random() * INTERVAL '90 days'
FROM generate_series(1, 200000),
     (SELECT array_agg(id) AS ids FROM users) AS u,
     (SELECT array_agg(id) AS ids FROM services) AS s;

ANALYZE tickets;