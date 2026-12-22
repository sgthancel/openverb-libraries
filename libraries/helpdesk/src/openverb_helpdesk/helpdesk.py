"""Manage support tickets and their durable event history."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


PRIORITIES = ("low", "normal", "high", "urgent")
TRANSITIONS = {
    "open": {"in_progress", "waiting", "resolved"},
    "in_progress": {"open", "waiting", "resolved"},
    "waiting": {"open", "in_progress", "resolved"},
    "resolved": {"open", "closed"},
    "closed": {"open"},
}


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def page_arguments(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 1000 or type(offset) is not int or not 0 <= offset <= 9_007_199_254_740_991:
        raise ValueError("Expected limit from 1 to 1000 and nonnegative offset.")
    return limit + 1, offset


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


class HelpdeskSession:
    """Expose host-owned support ticket operations through the OpenVerb executor."""

    def __init__(self, database):
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        with self._connect(write=True) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS helpdesk_tickets (
                    sequence INTEGER PRIMARY KEY, ticket_id TEXT UNIQUE NOT NULL,
                    requester_id TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
                    initial_priority TEXT NOT NULL,
                    priority TEXT NOT NULL CHECK(priority IN ('low','normal','high','urgent')),
                    status TEXT NOT NULL CHECK(status IN ('open','in_progress','waiting','resolved','closed')),
                    assignee_id TEXT, resolution TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS helpdesk_events (
                    sequence INTEGER PRIMARY KEY, event_id TEXT UNIQUE,
                    ticket_id TEXT NOT NULL REFERENCES helpdesk_tickets(ticket_id),
                    actor_id TEXT NOT NULL, event_type TEXT NOT NULL,
                    visibility TEXT NOT NULL CHECK(visibility IN ('public','internal')),
                    payload_json TEXT NOT NULL, previous_json TEXT,
                    recorded_at TEXT NOT NULL
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS helpdesk_events_ticket ON helpdesk_events(ticket_id,sequence)")
            connection.execute("CREATE INDEX IF NOT EXISTS helpdesk_tickets_status ON helpdesk_tickets(status,priority)")
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "ticket.create": self._create, "ticket.get": self._get, "ticket.list": self._list,
            "ticket.assign": self._assign, "ticket.prioritize": self._prioritize,
            "ticket.comment": self._comment, "ticket.transition": self._transition,
            "ticket.history": self._history,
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
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    @staticmethod
    def _find(connection, ticket_id):
        require_text(ticket_id, "ticket ID")
        row = connection.execute("SELECT * FROM helpdesk_tickets WHERE ticket_id=?", (ticket_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown ticket ID.")
        return dict(row)

    @staticmethod
    def _decode_event(row):
        event = dict(row)
        event["payload"] = json.loads(event.pop("payload_json"))
        previous = event.pop("previous_json")
        event["previous"] = json.loads(previous) if previous is not None else None
        return event

    def _create(self, ticket_id, requester_id, title, description, priority="normal"):
        require_text(ticket_id, "ticket ID")
        require_text(requester_id, "requester ID")
        require_text(title, "title")
        require_text(description, "description")
        if priority not in PRIORITIES:
            raise ValueError("Unknown ticket priority.")
        identity = {"ticket_id": ticket_id, "requester_id": requester_id, "title": title,
                    "description": description, "initial_priority": priority}
        now = self._now()
        with self._connect(write=True) as connection:
            inserted = connection.execute("""
                INSERT INTO helpdesk_tickets(ticket_id,requester_id,title,description,initial_priority,priority,
                                             status,created_at,updated_at)
                VALUES(?,?,?,?,?,?,'open',?,?) ON CONFLICT(ticket_id) DO NOTHING
            """, (*identity.values(), priority, now, now))
            ticket = self._find(connection, ticket_id)
            if any(ticket[key] != value for key, value in identity.items()):
                raise ValueError("Ticket ID already belongs to a different request.")
            if inserted.rowcount == 1:
                connection.execute("""
                    INSERT INTO helpdesk_events(ticket_id,actor_id,event_type,visibility,payload_json,recorded_at)
                    VALUES(?,?,'created','public',?,?)
                """, (ticket_id, requester_id, encode({"title": title, "description": description}), now))
            return {"ticket": ticket, "created": inserted.rowcount == 1}

    def _get(self, ticket_id):
        with self._connect() as connection:
            return {"ticket": self._find(connection, ticket_id)}

    def _list(self, status=None, priority=None, requester_id=None, assignee_id=None, limit=50, offset=0):
        if status is not None and (not isinstance(status, str) or status not in TRANSITIONS):
            raise ValueError("Unknown ticket status.")
        if priority is not None and priority not in PRIORITIES:
            raise ValueError("Unknown ticket priority.")
        for field, value in (("requester ID", requester_id), ("assignee ID", assignee_id)):
            if value is not None:
                require_text(value, field)
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT * FROM helpdesk_tickets
                WHERE (? IS NULL OR status=?) AND (? IS NULL OR priority=?)
                  AND (? IS NULL OR requester_id=?) AND (? IS NULL OR assignee_id=?)
                ORDER BY sequence LIMIT ? OFFSET ?
            """, (status, status, priority, priority, requester_id, requester_id, assignee_id, assignee_id,
                  *page_arguments(limit, offset))).fetchall()
        return {"tickets": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _record_event(self, ticket_id, event_id, actor_id, event_type, payload, visibility, update):
        require_text(event_id, "event ID")
        require_text(actor_id, "actor ID")
        encoded = encode(payload)
        with self._connect(write=True) as connection:
            ticket = self._find(connection, ticket_id)
            previous_event = connection.execute("SELECT * FROM helpdesk_events WHERE event_id=?", (event_id,)).fetchone()
            if previous_event is not None:
                if (previous_event["ticket_id"], previous_event["actor_id"], previous_event["event_type"],
                    previous_event["visibility"], previous_event["payload_json"]) != (
                    ticket_id, actor_id, event_type, visibility, encoded
                ):
                    raise ValueError("Event ID already belongs to a different ticket event.")
                return {"ticket": ticket, "event": self._decode_event(previous_event), "created": False}
            previous, changes = update(ticket)
            timestamp = self._now()
            changes["updated_at"] = timestamp
            # Column names come exclusively from the handlers below.
            assignments = ",".join(f"{column}=?" for column in changes)
            connection.execute(f"UPDATE helpdesk_tickets SET {assignments} WHERE ticket_id=?",
                               (*changes.values(), ticket_id))
            connection.execute("""
                INSERT INTO helpdesk_events(event_id,ticket_id,actor_id,event_type,visibility,payload_json,
                                            previous_json,recorded_at) VALUES(?,?,?,?,?,?,?,?)
            """, (event_id, ticket_id, actor_id, event_type, visibility, encoded,
                  encode(previous) if previous is not None else None, timestamp))
            event = connection.execute("SELECT * FROM helpdesk_events WHERE event_id=?", (event_id,)).fetchone()
            return {"ticket": self._find(connection, ticket_id), "event": self._decode_event(event), "created": True}

    def _assign(self, ticket_id, event_id, actor_id, assignee_id=None):
        if assignee_id is not None:
            require_text(assignee_id, "assignee ID")
        payload = {"assignee_id": assignee_id}
        return self._record_event(ticket_id, event_id, actor_id, "assignment", payload, "internal",
                                  lambda ticket: ({"assignee_id": ticket["assignee_id"]}, payload.copy()))

    def _prioritize(self, ticket_id, event_id, actor_id, priority):
        if priority not in PRIORITIES:
            raise ValueError("Unknown ticket priority.")
        payload = {"priority": priority}
        return self._record_event(ticket_id, event_id, actor_id, "priority", payload, "internal",
                                  lambda ticket: ({"priority": ticket["priority"]}, payload.copy()))

    def _comment(self, ticket_id, event_id, actor_id, message, visibility="public"):
        require_text(message, "comment message")
        if visibility not in ("public", "internal"):
            raise ValueError("Visibility must be public or internal.")
        return self._record_event(ticket_id, event_id, actor_id, "comment", {"message": message}, visibility,
                                  lambda _ticket: (None, {}))

    def _transition(self, ticket_id, event_id, actor_id, status, reason):
        require_text(reason, "transition reason")
        if not isinstance(status, str) or status not in TRANSITIONS:
            raise ValueError("Unknown ticket status.")

        def update(ticket):
            if status not in TRANSITIONS[ticket["status"]]:
                raise ValueError("Ticket cannot transition from its current status to the requested status.")
            changes = {"status": status}
            if status == "resolved":
                changes["resolution"] = reason
            elif status == "open":
                changes["resolution"] = None
            return {"status": ticket["status"], "resolution": ticket["resolution"]}, changes

        return self._record_event(ticket_id, event_id, actor_id, "transition",
                                  {"status": status, "reason": reason}, "internal", update)

    def _history(self, ticket_id, include_internal=False, limit=50, offset=0):
        if type(include_internal) is not bool:
            raise ValueError("include_internal must be boolean.")
        with self._connect() as connection:
            self._find(connection, ticket_id)
            rows = connection.execute("""
                SELECT * FROM helpdesk_events WHERE ticket_id=? AND (? OR visibility='public')
                ORDER BY sequence LIMIT ? OFFSET ?
            """, (ticket_id, include_internal, *page_arguments(limit, offset))).fetchall()
        return {"events": [self._decode_event(row) for row in rows[:limit]], "truncated": len(rows) > limit}
