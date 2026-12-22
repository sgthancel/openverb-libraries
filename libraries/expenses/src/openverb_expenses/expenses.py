"""Collect and review host-owned expense records in a persistent SQLite database."""

from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
import re
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


MAX_MONEY = 9_007_199_254_740_991
STATUSES = ("pending", "approved", "rejected")


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def date_value(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected a date in YYYY-MM-DD format.")
    return value


def filters(status, submitter_id, from_date, through_date):
    if status is not None and status not in STATUSES:
        raise ValueError("Expected pending, approved, or rejected status.")
    if submitter_id is not None:
        require_text(submitter_id, "submitter ID")
    if from_date is not None:
        date_value(from_date)
    if through_date is not None:
        date_value(through_date)
    if from_date is not None and through_date is not None and from_date > through_date:
        raise ValueError("Start date must not follow end date.")
    return (status, status, submitter_id, submitter_id, from_date, from_date, through_date, through_date)


FILTER_SQL = """
    WHERE (? IS NULL OR status=?)
      AND (? IS NULL OR submitter_id=?)
      AND (? IS NULL OR expense_date>=?)
      AND (? IS NULL OR expense_date<=?)
"""


class ExpenseSession:
    """Manage immutable expense submissions and explicit review transitions."""

    def __init__(self, database):
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        with self._connect(write=True) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS expense_records (
                    sequence INTEGER PRIMARY KEY,
                    expense_id TEXT UNIQUE NOT NULL,
                    submitter_id TEXT NOT NULL,
                    merchant TEXT NOT NULL,
                    description TEXT NOT NULL,
                    expense_date TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    minor_unit INTEGER NOT NULL CHECK(minor_unit BETWEEN 0 AND 6),
                    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor>0),
                    receipt_reference TEXT,
                    category TEXT,
                    status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')),
                    submitted_at TEXT NOT NULL,
                    reviewer_id TEXT,
                    review_reason TEXT,
                    reviewed_at TEXT
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS expense_status_date ON expense_records(status,expense_date)")
            connection.execute("CREATE INDEX IF NOT EXISTS expense_submitter_date ON expense_records(submitter_id,expense_date)")
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "expense.submit": self._submit,
            "expense.categorize": self._categorize,
            "expense.review": self._review,
            "expense.get": self._get,
            "expense.list": self._list,
            "expense.summarize": self._summarize,
        }.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @contextmanager
    def _connect(self, *, write=False):
        connection = sqlite3.connect(self._database, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            if write:
                connection.execute("BEGIN IMMEDIATE")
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
    def _find(connection, expense_id):
        require_text(expense_id, "expense ID")
        row = connection.execute("SELECT * FROM expense_records WHERE expense_id=?", (expense_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown expense ID.")
        return dict(row)

    def _submit(self, expense_id, submitter_id, merchant, description, expense_date, currency, minor_unit,
                amount_minor, receipt_reference=None):
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("Expected three-letter uppercase currency code.")
        if type(minor_unit) is not int or not 0 <= minor_unit <= 6:
            raise ValueError("Minor unit must be an integer from 0 to 6.")
        if type(amount_minor) is not int or not 1 <= amount_minor <= MAX_MONEY:
            raise ValueError("Expense amount must be positive integer minor units.")
        if receipt_reference is not None:
            require_text(receipt_reference, "receipt reference")
        fields = {
            "expense_id": require_text(expense_id, "expense ID"),
            "submitter_id": require_text(submitter_id, "submitter ID"),
            "merchant": require_text(merchant, "merchant"),
            "description": require_text(description, "description"),
            "expense_date": date_value(expense_date), "currency": currency, "minor_unit": minor_unit,
            "amount_minor": amount_minor, "receipt_reference": receipt_reference,
        }
        with self._connect(write=True) as connection:
            inserted = connection.execute("""
                INSERT INTO expense_records(expense_id,submitter_id,merchant,description,expense_date,currency,
                                            minor_unit,amount_minor,receipt_reference,status,submitted_at)
                VALUES (?,?,?,?,?,?,?,?,?,'pending',?) ON CONFLICT(expense_id) DO NOTHING
            """, (*fields.values(), self._now()))
            record = self._find(connection, expense_id)
            if any(record[key] != value for key, value in fields.items()):
                raise ValueError("Expense ID already belongs to a different submission.")
            return {"expense": record, "created": inserted.rowcount == 1}

    def _categorize(self, expense_id, category):
        require_text(category, "category")
        with self._connect(write=True) as connection:
            expense = self._find(connection, expense_id)
            if expense["category"] == category:
                return {"expense": expense, "changed": False}
            if expense["status"] != "pending":
                raise ValueError("Only pending expenses can be recategorized.")
            connection.execute("UPDATE expense_records SET category=? WHERE expense_id=?", (category, expense_id))
            return {"expense": self._find(connection, expense_id), "changed": True}

    def _review(self, expense_id, reviewer_id, decision, reason):
        require_text(reviewer_id, "reviewer ID")
        require_text(reason, "review reason")
        if decision not in ("approved", "rejected"):
            raise ValueError("Decision must be approved or rejected.")
        with self._connect(write=True) as connection:
            expense = self._find(connection, expense_id)
            if expense["status"] != "pending":
                if (expense["status"], expense["reviewer_id"], expense["review_reason"]) == (decision, reviewer_id, reason):
                    return {"expense": expense, "changed": False}
                raise ValueError("Expense has already received a review decision.")
            connection.execute("""
                UPDATE expense_records SET status=?,reviewer_id=?,review_reason=?,reviewed_at=? WHERE expense_id=?
            """, (decision, reviewer_id, reason, self._now(), expense_id))
            return {"expense": self._find(connection, expense_id), "changed": True}

    def _get(self, expense_id):
        with self._connect() as connection:
            return {"expense": self._find(connection, expense_id)}

    def _list(self, status=None, submitter_id=None, from_date=None, through_date=None, limit=50, offset=0):
        if type(limit) is not int or not 1 <= limit <= 1000 or type(offset) is not int or not 0 <= offset <= MAX_MONEY:
            raise ValueError("Expected limit from 1 to 1000 and a nonnegative offset.")
        arguments = filters(status, submitter_id, from_date, through_date)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM expense_records " + FILTER_SQL + " ORDER BY sequence LIMIT ? OFFSET ?",
                (*arguments, limit + 1, offset),
            ).fetchall()
        return {"expenses": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _summarize(self, status="approved", submitter_id=None, from_date=None, through_date=None):
        arguments = filters(status, submitter_id, from_date, through_date)
        totals = {}
        count = 0
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT currency,minor_unit,category,amount_minor FROM expense_records
            """ + FILTER_SQL + " ORDER BY currency,minor_unit,category", arguments)
            # Python integers preserve exact totals beyond SQLite's integer sum range.
            for row in rows:
                key = (row["currency"], row["minor_unit"], row["category"])
                group = totals.setdefault(key, {"currency": key[0], "minor_unit": key[1], "category": key[2],
                                                "amount_minor": 0, "count": 0})
                group["amount_minor"] += row["amount_minor"]
                group["count"] += 1
                count += 1
        return {"groups": list(totals.values()), "expense_count": count}
