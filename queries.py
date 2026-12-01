"""SQL queries for the queue, written with text() and named parameters."""
from sqlalchemy import text

from models import db

WAITING_LIST = text("""
    SELECT t.id,
           u.name  AS person,
           s.name  AS service,
            t.status,
           t.created_at,
           COALESCE(
               t.status = 'waiting'
               AND now() - t.created_at >
                   (SELECT AVG(now() - w.created_at)
                    FROM tickets w
                    WHERE w.status = 'waiting'),
               false) AS long_wait
    FROM tickets t
    JOIN users u    ON u.id = t.user_id
    JOIN services s ON s.id = t.service_id
    WHERE t.status IN ('waiting', 'called')
      AND (CAST(:service_id AS integer) IS NULL OR t.service_id = :service_id)
    ORDER BY t.created_at, t.id
""")


def waiting_list(service_id=None):
    return db.session.execute(WAITING_LIST, {"service_id": service_id}).mappings().all()


POSITION = text("""
    WITH line AS (
        SELECT id,
               ROW_NUMBER() OVER (PARTITION BY service_id ORDER BY created_at, id) AS position,
               COUNT(*)     OVER (PARTITION BY service_id)                         AS in_line
        FROM tickets
        WHERE status = 'waiting'
    )
    SELECT position, in_line FROM line WHERE id = :ticket_id
""")


def queue_position(ticket_id):
    """Return (position, in_line) for a waiting ticket, or (None, None) if it is not waiting."""
    row = db.session.execute(POSITION, {"ticket_id": ticket_id}).first()
    return (row.position, row.in_line) if row else (None, None)

DAILY_SUMMARY = text("""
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
""")


def daily_summary():
    return db.session.execute(DAILY_SUMMARY).mappings().all()


SERVICES_TODAY = text("""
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
""")


def services_today():
    return db.session.execute(SERVICES_TODAY).mappings().all()

CALL_NEXT = text("""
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
""")


def call_next_ticket(service_id=None, barber_id=None):
    """Call the oldest waiting ticket. Returns its id, or None if nobody is waiting."""
    row = db.session.execute(
        CALL_NEXT, {"service_id": service_id, "barber_id": barber_id}
    ).first()
    db.session.commit()
    return row.id if row else None

BARBER_NO_SHOWS = text("""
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
""")


def barber_no_shows():
    return db.session.execute(BARBER_NO_SHOWS).mappings().all()