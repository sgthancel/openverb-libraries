"""Calculate exact invoice totals and persist a host-owned invoice lifecycle."""

from contextlib import contextmanager
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


MAX_MONEY = 9_007_199_254_740_991
QUANTITY = re.compile(r"(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,6})?")
CURRENCY = re.compile(r"[A-Z]{3}")


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected a nonempty {field}.")
    return value


def money(value, field):
    if type(value) is not int or not 0 <= value <= MAX_MONEY:
        raise ValueError(f"{field} must be a nonnegative integer in minor units.")
    return value


def date_value(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected a date in YYYY-MM-DD format.")
    return value


def quantity_value(value):
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not QUANTITY.fullmatch(value):
        raise ValueError("Quantity must be a positive integer or decimal string with up to six fractional places.")
    whole, separator, fraction = value.partition(".")
    numerator = int(whole + fraction)
    if numerator == 0:
        raise ValueError("Quantity must be positive.")
    normalized = whole + ("." + fraction.rstrip("0") if fraction.rstrip("0") else "")
    return normalized, numerator, 10 ** len(fraction)


def calculate(currency, minor_unit, lines):
    if not isinstance(currency, str) or not CURRENCY.fullmatch(currency):
        raise ValueError("Expected a three-letter uppercase currency code.")
    if type(minor_unit) is not int or not 0 <= minor_unit <= 6:
        raise ValueError("Minor unit must be an integer from 0 to 6.")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 1000:
        raise ValueError("Provide 1 to 1000 invoice lines.")
    calculated = []
    totals = {key: 0 for key in ("subtotal_minor", "discount_minor", "net_minor", "tax_minor", "total_minor")}
    required = {"description", "quantity", "unit_price_minor"}
    for line in lines:
        if not isinstance(line, dict) or not required <= line.keys() or line.keys() - required - {"discount_minor", "tax_minor"}:
            raise ValueError("Each line needs a description, quantity, and unit price, with optional discount and tax amounts.")
        description = require_text(line["description"], "line description")
        quantity, numerator, denominator = quantity_value(line["quantity"])
        price = money(line["unit_price_minor"], "Unit price")
        # Round each nonnegative line subtotal half up using integer arithmetic.
        subtotal = money((2 * numerator * price + denominator) // (2 * denominator), "Line subtotal")
        discount = money(line.get("discount_minor", 0), "Discount")
        tax = money(line.get("tax_minor", 0), "Tax")
        if discount > subtotal:
            raise ValueError("Line discount exceeds the subtotal.")
        net = subtotal - discount
        total = money(net + tax, "Line total")
        amounts = {"subtotal_minor": subtotal, "discount_minor": discount, "net_minor": net,
                   "tax_minor": tax, "total_minor": total}
        calculated.append({"description": description, "quantity": quantity,
                           "unit_price_minor": price, **amounts})
        for key, amount in amounts.items():
            totals[key] = money(totals[key] + amount, "Invoice " + key)
    return {"currency": currency, "minor_unit": minor_unit, "lines": calculated, "totals": totals}


class InvoiceSession:
    """Manage immutable invoice data and explicit lifecycle transitions in SQLite."""

    def __init__(self, database):
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS invoicing_records (
                    sequence INTEGER PRIMARY KEY,
                    invoice_id TEXT UNIQUE NOT NULL,
                    document_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('draft','issued','void')),
                    invoice_number TEXT UNIQUE,
                    created_at TEXT NOT NULL,
                    issued_at TEXT,
                    voided_at TEXT,
                    void_reason TEXT
                );
                CREATE INDEX IF NOT EXISTS invoicing_status ON invoicing_records(status, sequence);
            """)
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "invoice.calculate": calculate,
            "invoice.create": self._create,
            "invoice.get": self._get,
            "invoice.list": self._list,
            "invoice.issue": self._issue,
            "invoice.void": self._void,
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
    def _record(row):
        record = dict(row)
        document = json.loads(record.pop("document_json"))
        return {**record, **document}

    @staticmethod
    def _find(connection, invoice_id):
        require_text(invoice_id, "invoice ID")
        row = connection.execute("SELECT * FROM invoicing_records WHERE invoice_id=?", (invoice_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown invoice ID.")
        return row

    def _create(self, invoice_id, seller, buyer, invoice_date, currency, minor_unit, lines, due_date=None):
        require_text(invoice_id, "invoice ID")
        document = {"seller": require_text(seller, "seller"), "buyer": require_text(buyer, "buyer"),
                    "invoice_date": date_value(invoice_date), "due_date": None,
                    **calculate(currency, minor_unit, lines)}
        if due_date is not None:
            document["due_date"] = date_value(due_date)
            if due_date < invoice_date:
                raise ValueError("Due date must not precede the invoice date.")
        encoded = json.dumps(document, sort_keys=True, ensure_ascii=False)
        with self._connect(write=True) as connection:
            inserted = connection.execute("""
                INSERT INTO invoicing_records(invoice_id,document_json,status,created_at)
                VALUES (?,?,'draft',?) ON CONFLICT(invoice_id) DO NOTHING
            """, (invoice_id, encoded, self._now()))
            row = self._find(connection, invoice_id)
            if row["document_json"] != encoded:
                raise ValueError("Invoice ID already belongs to a different invoice.")
            return {"invoice": self._record(row), "created": inserted.rowcount == 1}

    def _get(self, invoice_id):
        with self._connect() as connection:
            return {"invoice": self._record(self._find(connection, invoice_id))}

    def _list(self, status=None, limit=50, offset=0):
        if status is not None and status not in ("draft", "issued", "void"):
            raise ValueError("Expected draft, issued, or void status.")
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= MAX_MONEY:
            raise ValueError("Expected limit from 1 to 100 and a nonnegative offset.")
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT * FROM invoicing_records WHERE (? IS NULL OR status=?)
                ORDER BY sequence LIMIT ? OFFSET ?
            """, (status, status, limit + 1, offset)).fetchall()
        summaries = []
        for row in rows[:limit]:
            record = self._record(row)
            summary = {key: record[key] for key in ("invoice_id", "invoice_number", "invoice_date", "status",
                                                    "buyer", "currency", "minor_unit")}
            summary["total_minor"] = record["totals"]["total_minor"]
            summaries.append(summary)
        return {"invoices": summaries, "truncated": len(rows) > limit}

    def _issue(self, invoice_id, invoice_number):
        require_text(invoice_number, "invoice number")
        with self._connect(write=True) as connection:
            row = self._find(connection, invoice_id)
            if row["status"] == "issued" and row["invoice_number"] == invoice_number:
                return {"invoice": self._record(row), "changed": False}
            if row["status"] != "draft":
                raise ValueError("Only a draft invoice can be issued.")
            previous = connection.execute("SELECT 1 FROM invoicing_records WHERE invoice_number=?", (invoice_number,)).fetchone()
            if previous is not None:
                raise ValueError("Invoice number is already assigned.")
            connection.execute("""
                UPDATE invoicing_records SET status='issued',invoice_number=?,issued_at=? WHERE invoice_id=?
            """, (invoice_number, self._now(), invoice_id))
            return {"invoice": self._record(self._find(connection, invoice_id)), "changed": True}

    def _void(self, invoice_id, reason):
        require_text(reason, "void reason")
        with self._connect(write=True) as connection:
            row = self._find(connection, invoice_id)
            if row["status"] == "void":
                if row["void_reason"] != reason:
                    raise ValueError("Invoice was already voided for a different reason.")
                return {"invoice": self._record(row), "changed": False}
            connection.execute("""
                UPDATE invoicing_records SET status='void',voided_at=?,void_reason=? WHERE invoice_id=?
            """, (self._now(), reason, invoice_id))
            return {"invoice": self._record(self._find(connection, invoice_id)), "changed": True}
