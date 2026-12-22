"""Persist balanced, immutable double-entry journal records in SQLite."""

from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
import re
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


MAX_MONEY = 9_007_199_254_740_991
ACCOUNT_TYPES = {"asset", "liability", "equity", "revenue", "expense"}


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def date_value(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected date in YYYY-MM-DD format.")
    return value


def page_arguments(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 1000 or type(offset) is not int or not 0 <= offset <= MAX_MONEY:
        raise ValueError("Expected limit from 1 to 1000 and a nonnegative offset.")
    return limit + 1, offset


def posting_amount(value):
    if type(value) is not int or not 0 <= value <= MAX_MONEY:
        raise ValueError("Posting amounts must be nonnegative integer minor units.")
    return value


def posting_lines(lines):
    if not isinstance(lines, list) or not 2 <= len(lines) <= 1000:
        raise ValueError("Supply 2 to 1000 posting lines.")
    normalized = []
    for line in lines:
        if not isinstance(line, dict) or "account_id" not in line or line.keys() - {"account_id", "debit_minor", "credit_minor"}:
            raise ValueError("Each posting needs an account ID and debit or credit amount.")
        account_id = require_text(line["account_id"], "account ID")
        debit = posting_amount(line.get("debit_minor", 0))
        credit = posting_amount(line.get("credit_minor", 0))
        if (debit == 0) == (credit == 0):
            raise ValueError("Each posting requires exactly one positive debit or credit.")
        normalized.append({"account_id": account_id, "debit_minor": debit, "credit_minor": credit})
    debit = sum(line["debit_minor"] for line in normalized)
    credit = sum(line["credit_minor"] for line in normalized)
    if debit != credit or debit > MAX_MONEY:
        raise ValueError("Journal debits and credits must balance within the supported entry amount.")
    return normalized, debit


class AccountingSession:
    """Provide a persistent, single-currency accounting ledger via OpenVerb."""

    def __init__(self, database, *, currency, minor_unit):
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("Expected three-letter uppercase currency code.")
        if type(minor_unit) is not int or not 0 <= minor_unit <= 6:
            raise ValueError("Minor unit must be an integer from 0 to 6.")
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        self._currency = {"currency": currency, "minor_unit": minor_unit}
        with self._connect(write=True) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS accounting_metadata (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    currency TEXT NOT NULL,
                    minor_unit INTEGER NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS accounting_accounts (
                    account_id TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL,
                    account_type TEXT NOT NULL CHECK(account_type IN ('asset','liability','equity','revenue','expense'))
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS accounting_entries (
                    sequence INTEGER PRIMARY KEY,
                    entry_id TEXT UNIQUE NOT NULL,
                    entry_date TEXT NOT NULL,
                    memo TEXT NOT NULL,
                    total_minor INTEGER NOT NULL CHECK(total_minor > 0),
                    reversal_of TEXT UNIQUE REFERENCES accounting_entries(entry_id),
                    recorded_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS accounting_lines (
                    entry_id TEXT NOT NULL REFERENCES accounting_entries(entry_id),
                    line_number INTEGER NOT NULL,
                    account_id TEXT NOT NULL REFERENCES accounting_accounts(account_id),
                    debit_minor INTEGER NOT NULL,
                    credit_minor INTEGER NOT NULL,
                    PRIMARY KEY(entry_id,line_number),
                    CHECK(typeof(debit_minor)='integer' AND typeof(credit_minor)='integer'),
                    CHECK((debit_minor>0 AND credit_minor=0) OR (credit_minor>0 AND debit_minor=0))
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS accounting_lines_account ON accounting_lines(account_id,entry_id)")
            connection.execute("CREATE INDEX IF NOT EXISTS accounting_entries_date ON accounting_entries(entry_date,sequence)")
            connection.execute("""
                INSERT INTO accounting_metadata(singleton,currency,minor_unit) VALUES(1,?,?)
                ON CONFLICT(singleton) DO NOTHING
            """, (currency, minor_unit))
            row = connection.execute("SELECT currency,minor_unit FROM accounting_metadata WHERE singleton=1").fetchone()
            if dict(row) != self._currency:
                raise ValueError("Ledger currency configuration cannot change.")
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "account.register": self._register_account,
            "account.list": self._list_accounts,
            "account.balance": self._balance,
            "journal.post": self._post,
            "journal.get": self._get,
            "journal.list": self._list_entries,
            "journal.reverse": self._reverse,
            "ledger.trial_balance": self._trial_balance,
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
    def _account(connection, account_id):
        require_text(account_id, "account ID")
        row = connection.execute("SELECT * FROM accounting_accounts WHERE account_id=?", (account_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown ledger account.")
        return dict(row)

    def _register_account(self, account_id, name, account_type):
        require_text(account_id, "account ID")
        require_text(name, "account name")
        if not isinstance(account_type, str) or account_type not in ACCOUNT_TYPES:
            raise ValueError("Unknown account type.")
        account = {"account_id": account_id, "name": name, "account_type": account_type}
        with self._connect(write=True) as connection:
            cursor = connection.execute("""
                INSERT INTO accounting_accounts(account_id,name,account_type) VALUES(?,?,?)
                ON CONFLICT(account_id) DO NOTHING
            """, (account_id, name, account_type))
            if self._account(connection, account_id) != account:
                raise ValueError("Account ID already belongs to a different account.")
            return {"account": account, "created": cursor.rowcount == 1}

    def _list_accounts(self, limit=50, offset=0):
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM accounting_accounts ORDER BY account_id LIMIT ? OFFSET ?",
                                      page_arguments(limit, offset)).fetchall()
        return {"accounts": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _entry(self, connection, entry_id):
        require_text(entry_id, "entry ID")
        row = connection.execute("SELECT * FROM accounting_entries WHERE entry_id=?", (entry_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown journal entry.")
        lines = connection.execute("""
            SELECT account_id,debit_minor,credit_minor FROM accounting_lines
            WHERE entry_id=? ORDER BY line_number
        """, (entry_id,)).fetchall()
        return {**dict(row), **self._currency, "lines": [dict(line) for line in lines]}

    def _insert(self, connection, entry_id, entry_date, memo, lines, reversal_of=None):
        require_text(entry_id, "entry ID")
        date_value(entry_date)
        require_text(memo, "memo")
        normalized, total = posting_lines(lines)
        fields = {"entry_id": entry_id, "entry_date": entry_date, "memo": memo,
                  "total_minor": total, "reversal_of": reversal_of, "lines": normalized}
        if connection.execute("SELECT 1 FROM accounting_entries WHERE entry_id=?", (entry_id,)).fetchone():
            existing = self._entry(connection, entry_id)
            if any(existing[key] != value for key, value in fields.items()):
                raise ValueError("Entry ID already belongs to a different journal.")
            return {"entry": existing, "created": False}
        for account_id in {line["account_id"] for line in normalized}:
            self._account(connection, account_id)
        if reversal_of is not None and connection.execute(
            "SELECT 1 FROM accounting_entries WHERE reversal_of=?", (reversal_of,)
        ).fetchone():
            raise ValueError("Journal entry already has a reversal.")
        connection.execute("""
            INSERT INTO accounting_entries(entry_id,entry_date,memo,total_minor,reversal_of,recorded_at)
            VALUES(?,?,?,?,?,?)
        """, (entry_id, entry_date, memo, total, reversal_of, datetime.now(timezone.utc).isoformat(timespec="milliseconds")))
        connection.executemany("""
            INSERT INTO accounting_lines(entry_id,line_number,account_id,debit_minor,credit_minor)
            VALUES(?,?,?,?,?)
        """, [(entry_id, position, line["account_id"], line["debit_minor"], line["credit_minor"])
              for position, line in enumerate(normalized, 1)])
        return {"entry": self._entry(connection, entry_id), "created": True}

    def _post(self, entry_id, entry_date, memo, lines):
        with self._connect(write=True) as connection:
            return self._insert(connection, entry_id, entry_date, memo, lines)

    def _reverse(self, entry_id, original_entry_id, entry_date, memo):
        date_value(entry_date)
        with self._connect(write=True) as connection:
            original = self._entry(connection, original_entry_id)
            if entry_date < original["entry_date"]:
                raise ValueError("Reversal date must not precede the original entry.")
            lines = [{"account_id": line["account_id"], "debit_minor": line["credit_minor"],
                      "credit_minor": line["debit_minor"]} for line in original["lines"]]
            return self._insert(connection, entry_id, entry_date, memo, lines, reversal_of=original_entry_id)

    def _get(self, entry_id):
        with self._connect() as connection:
            return {"entry": self._entry(connection, entry_id)}

    def _list_entries(self, through_date=None, limit=50, offset=0):
        if through_date is not None:
            date_value(through_date)
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT * FROM accounting_entries WHERE (? IS NULL OR entry_date<=?)
                ORDER BY sequence LIMIT ? OFFSET ?
            """, (through_date, through_date, *page_arguments(limit, offset))).fetchall()
        return {"entries": [{**dict(row), **self._currency} for row in rows[:limit]], "truncated": len(rows) > limit}

    @staticmethod
    def _totals(connection, through_date, account_id=None):
        if through_date is not None:
            date_value(through_date)
        rows = connection.execute("""
            SELECT l.account_id,l.debit_minor,l.credit_minor FROM accounting_lines l
            JOIN accounting_entries e ON e.entry_id=l.entry_id
            WHERE (? IS NULL OR e.entry_date<=?) AND (? IS NULL OR l.account_id=?)
        """, (through_date, through_date, account_id, account_id))
        # Accumulate with Python integers to avoid SQLite integer SUM overflow.
        totals = {}
        for row in rows:
            amounts = totals.setdefault(row["account_id"], [0, 0])
            amounts[0] += row["debit_minor"]
            amounts[1] += row["credit_minor"]
        return totals

    def _balance(self, account_id, through_date=None):
        with self._connect() as connection:
            account = self._account(connection, account_id)
            debit, credit = self._totals(connection, through_date, account_id).get(account_id, (0, 0))
        return {**self._currency, "account": account, "debit_minor": debit, "credit_minor": credit,
                "balance_minor": debit - credit}

    def _trial_balance(self, through_date=None):
        with self._connect() as connection:
            accounts = connection.execute("SELECT * FROM accounting_accounts ORDER BY account_id").fetchall()
            totals = self._totals(connection, through_date)
        balances = []
        total_debit = total_credit = 0
        for account in accounts:
            debit, credit = totals.get(account["account_id"], (0, 0))
            debit_balance = max(debit - credit, 0)
            credit_balance = max(credit - debit, 0)
            total_debit += debit_balance
            total_credit += credit_balance
            balances.append({**dict(account), "debit_minor": debit_balance, "credit_minor": credit_balance})
        return {**self._currency, "accounts": balances, "debit_minor": total_debit,
                "credit_minor": total_credit, "balanced": total_debit == total_credit}
