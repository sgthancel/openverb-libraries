"""Manage capacity-limited resource reservations in SQLite."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


MAX_UNITS = 9_007_199_254_740_991
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def positive_units(value):
    if type(value) is not int or not 1 <= value <= MAX_UNITS:
        raise ValueError("Capacity and units must be positive integers.")
    return value


def normalize_time(value):
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        raise ValueError("Expected an offset-aware ISO timestamp with seconds.")
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (ValueError, OverflowError) as error:
        raise ValueError("Invalid reservation timestamp.") from error


def interval(start, end):
    start, end = normalize_time(start), normalize_time(end)
    if start >= end:
        raise ValueError("Reservation end must follow its start.")
    return start, end


def page_arguments(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 1000 or type(offset) is not int or not 0 <= offset <= MAX_UNITS:
        raise ValueError("Expected limit from 1 to 1000 and nonnegative offset.")
    return limit + 1, offset


class BookingSession:
    """Expose persistent reservation operations through the OpenVerb executor."""

    def __init__(self, database):
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        with self._connect(write=True) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS booking_resources (
                    resource_id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL,
                    capacity INTEGER NOT NULL CHECK(typeof(capacity)='integer' AND capacity>0)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS booking_reservations (
                    sequence INTEGER PRIMARY KEY, reservation_id TEXT UNIQUE NOT NULL,
                    resource_id TEXT NOT NULL REFERENCES booking_resources(resource_id),
                    customer_id TEXT NOT NULL, units INTEGER NOT NULL CHECK(typeof(units)='integer' AND units>0),
                    original_start TEXT NOT NULL, original_end TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('confirmed','cancelled')),
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, cancelled_at TEXT, cancel_reason TEXT,
                    CHECK(start<end)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS booking_changes (
                    sequence INTEGER PRIMARY KEY, change_id TEXT UNIQUE NOT NULL,
                    reservation_id TEXT NOT NULL REFERENCES booking_reservations(reservation_id),
                    previous_start TEXT NOT NULL, previous_end TEXT NOT NULL,
                    start TEXT NOT NULL, end TEXT NOT NULL, reason TEXT NOT NULL, recorded_at TEXT NOT NULL
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS booking_overlap ON booking_reservations(resource_id,status,start,end)")
            connection.execute("CREATE INDEX IF NOT EXISTS booking_changes_reservation ON booking_changes(reservation_id,sequence)")
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "resource.register": self._register, "resource.list": self._resources,
            "availability.check": self._availability, "reservation.book": self._book,
            "reservation.get": self._get, "reservation.list": self._list,
            "reservation.reschedule": self._reschedule, "reservation.history": self._history,
            "reservation.cancel": self._cancel,
        }.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @contextmanager
    def _connect(self, *, write=False):
        connection = sqlite3.connect(self._database, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _wrap(verb, handler):
        def run(params):
            return {"verb": verb, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

    @staticmethod
    def _resource(connection, resource_id):
        require_text(resource_id, "resource ID")
        row = connection.execute("SELECT * FROM booking_resources WHERE resource_id=?", (resource_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown resource.")
        return dict(row)

    @staticmethod
    def _reservation(connection, reservation_id):
        require_text(reservation_id, "reservation ID")
        row = connection.execute("SELECT * FROM booking_reservations WHERE reservation_id=?", (reservation_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown reservation.")
        return dict(row)

    def _register(self, resource_id, name, capacity):
        resource = {"resource_id": require_text(resource_id, "resource ID"),
                    "name": require_text(name, "resource name"), "capacity": positive_units(capacity)}
        with self._connect(write=True) as connection:
            inserted = connection.execute("""
                INSERT INTO booking_resources(resource_id,name,capacity) VALUES(?,?,?)
                ON CONFLICT(resource_id) DO NOTHING
            """, (resource_id, name, capacity))
            if self._resource(connection, resource_id) != resource:
                raise ValueError("Resource ID already belongs to a different resource.")
            return {"resource": resource, "created": inserted.rowcount == 1}

    def _resources(self, limit=50, offset=0):
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM booking_resources ORDER BY resource_id LIMIT ? OFFSET ?",
                                      page_arguments(limit, offset)).fetchall()
        return {"resources": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    @staticmethod
    def _free_units(connection, resource_id, capacity, start, end, exclude=None):
        rows = connection.execute("""
            SELECT start,end,units FROM booking_reservations
            WHERE resource_id=? AND status='confirmed' AND start<? AND end>?
              AND (? IS NULL OR reservation_id<>?)
        """, (resource_id, end, start, exclude, exclude))
        # Sweep clipped half-open intervals. Simultaneous arrivals and departures are netted.
        changes = {}
        for row in rows:
            left, right = max(start, row["start"]), min(end, row["end"])
            changes[left] = changes.get(left, 0) + row["units"]
            changes[right] = changes.get(right, 0) - row["units"]
        occupied = peak = 0
        for point in sorted(changes):
            occupied += changes[point]
            peak = max(peak, occupied)
        return capacity - peak

    def _availability(self, resource_id, start, end, units=1):
        start, end = interval(start, end)
        positive_units(units)
        with self._connect() as connection:
            capacity = self._resource(connection, resource_id)["capacity"]
            free = self._free_units(connection, resource_id, capacity, start, end)
        return {"resource_id": resource_id, "start": start, "end": end, "capacity": capacity,
                "available_units": free, "available": units <= free}

    def _book(self, reservation_id, resource_id, customer_id, start, end, units=1):
        require_text(reservation_id, "reservation ID")
        require_text(customer_id, "customer ID")
        start, end = interval(start, end)
        positive_units(units)
        identity = {"resource_id": resource_id, "customer_id": customer_id, "units": units,
                    "original_start": start, "original_end": end}
        with self._connect(write=True) as connection:
            capacity = self._resource(connection, resource_id)["capacity"]
            previous = connection.execute("SELECT * FROM booking_reservations WHERE reservation_id=?", (reservation_id,)).fetchone()
            if previous is not None:
                if any(previous[key] != value for key, value in identity.items()):
                    raise ValueError("Reservation ID already belongs to a different request.")
                return {"reservation": dict(previous), "created": False}
            if units > self._free_units(connection, resource_id, capacity, start, end):
                raise ValueError("Insufficient capacity for the requested interval.")
            now = self._now()
            connection.execute("""
                INSERT INTO booking_reservations(reservation_id,resource_id,customer_id,units,original_start,
                    original_end,start,end,status,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,'confirmed',?,?)
            """, (reservation_id, resource_id, customer_id, units, start, end, start, end, now, now))
            return {"reservation": self._reservation(connection, reservation_id), "created": True}

    def _get(self, reservation_id):
        with self._connect() as connection:
            return {"reservation": self._reservation(connection, reservation_id)}

    def _list(self, resource_id=None, customer_id=None, status=None, start=None, end=None, limit=50, offset=0):
        if customer_id is not None:
            require_text(customer_id, "customer ID")
        if status is not None and status not in ("confirmed", "cancelled"):
            raise ValueError("Unknown reservation status.")
        if start is not None and end is not None:
            start, end = interval(start, end)
        else:
            if start is not None:
                start = normalize_time(start)
            if end is not None:
                end = normalize_time(end)
        with self._connect() as connection:
            if resource_id is not None:
                self._resource(connection, resource_id)
            rows = connection.execute("""
                SELECT * FROM booking_reservations
                WHERE (? IS NULL OR resource_id=?) AND (? IS NULL OR customer_id=?)
                  AND (? IS NULL OR status=?) AND (? IS NULL OR end>?) AND (? IS NULL OR start<?)
                ORDER BY start,sequence LIMIT ? OFFSET ?
            """, (resource_id, resource_id, customer_id, customer_id, status, status,
                  start, start, end, end, *page_arguments(limit, offset))).fetchall()
        return {"reservations": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _reschedule(self, reservation_id, change_id, start, end, reason):
        require_text(change_id, "change ID")
        require_text(reason, "rescheduling reason")
        start, end = interval(start, end)
        with self._connect(write=True) as connection:
            reservation = self._reservation(connection, reservation_id)
            previous = connection.execute("SELECT * FROM booking_changes WHERE change_id=?", (change_id,)).fetchone()
            if previous is not None:
                if (previous["reservation_id"], previous["start"], previous["end"], previous["reason"]) != (
                    reservation_id, start, end, reason
                ):
                    raise ValueError("Change ID already belongs to a different rescheduling.")
                return {"reservation": reservation, "change": dict(previous), "created": False}
            if reservation["status"] != "confirmed":
                raise ValueError("Only confirmed reservations can be rescheduled.")
            resource_id = reservation["resource_id"]
            capacity = self._resource(connection, resource_id)["capacity"]
            free = self._free_units(connection, resource_id, capacity, start, end, exclude=reservation_id)
            if reservation["units"] > free:
                raise ValueError("Insufficient capacity for the requested interval.")
            now = self._now()
            connection.execute("""
                INSERT INTO booking_changes(change_id,reservation_id,previous_start,previous_end,start,end,reason,recorded_at)
                VALUES(?,?,?,?,?,?,?,?)
            """, (change_id, reservation_id, reservation["start"], reservation["end"], start, end, reason, now))
            connection.execute("UPDATE booking_reservations SET start=?,end=?,updated_at=? WHERE reservation_id=?",
                               (start, end, now, reservation_id))
            change = connection.execute("SELECT * FROM booking_changes WHERE change_id=?", (change_id,)).fetchone()
            return {"reservation": self._reservation(connection, reservation_id), "change": dict(change), "created": True}

    def _history(self, reservation_id, limit=50, offset=0):
        with self._connect() as connection:
            self._reservation(connection, reservation_id)
            rows = connection.execute("""
                SELECT * FROM booking_changes WHERE reservation_id=? ORDER BY sequence LIMIT ? OFFSET ?
            """, (reservation_id, *page_arguments(limit, offset))).fetchall()
        return {"changes": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _cancel(self, reservation_id, reason):
        require_text(reason, "cancellation reason")
        with self._connect(write=True) as connection:
            reservation = self._reservation(connection, reservation_id)
            if reservation["status"] == "cancelled":
                if reservation["cancel_reason"] != reason:
                    raise ValueError("Reservation was cancelled for a different reason.")
                return {"reservation": reservation, "changed": False}
            now = self._now()
            connection.execute("""
                UPDATE booking_reservations SET status='cancelled',cancel_reason=?,cancelled_at=?,updated_at=?
                WHERE reservation_id=?
            """, (reason, now, now, reservation_id))
            return {"reservation": self._reservation(connection, reservation_id), "changed": True}
