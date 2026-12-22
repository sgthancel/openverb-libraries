"""Persist reviewed purchases and goods receipts in a host-owned SQLite database."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


MAX_AMOUNT = 9_007_199_254_740_991
REQUEST_STATUSES = ("pending", "approved", "rejected")
ORDER_STATUSES = ("ordered", "partial", "received", "cancelled")


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def quantity(value):
    if type(value) is not int or not 1 <= value <= MAX_AMOUNT:
        raise ValueError("Quantity must be a positive integer of base units.")
    return value


def page_arguments(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 1000 or type(offset) is not int or not 0 <= offset <= MAX_AMOUNT:
        raise ValueError("Expected limit from 1 to 1000 and nonnegative offset.")
    return limit + 1, offset


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def request_lines(lines):
    if not isinstance(lines, list) or not 1 <= len(lines) <= 1000:
        raise ValueError("Provide 1 to 1000 purchase lines.")
    required = {"line_id", "description", "unit", "quantity", "unit_price_minor"}
    normalized = []
    seen = set()
    total = 0
    for line in lines:
        if not isinstance(line, dict) or line.keys() != required:
            raise ValueError("Each line needs an ID, description, base unit, quantity, and unit price.")
        line_id = require_text(line["line_id"], "line ID")
        if line_id in seen:
            raise ValueError("Purchase line IDs must be unique.")
        seen.add(line_id)
        count = quantity(line["quantity"])
        price = line["unit_price_minor"]
        if type(price) is not int or not 0 <= price <= MAX_AMOUNT:
            raise ValueError("Unit price must be a nonnegative integer in minor units.")
        subtotal = count * price
        total += subtotal
        if total > MAX_AMOUNT:
            raise ValueError("Purchase total exceeds the supported amount.")
        normalized.append({"line_id": line_id, "description": require_text(line["description"], "description"),
                           "unit": require_text(line["unit"], "unit"), "quantity": count,
                           "unit_price_minor": price, "subtotal_minor": subtotal})
    return normalized, total


def receipt_lines(lines):
    if not isinstance(lines, list) or not 1 <= len(lines) <= 1000:
        raise ValueError("Provide 1 to 1000 receipt lines.")
    counts = {}
    for line in lines:
        if not isinstance(line, dict) or line.keys() != {"line_id", "quantity"}:
            raise ValueError("Each receipt line needs an order line ID and quantity.")
        line_id = require_text(line["line_id"], "line ID")
        if line_id in counts:
            raise ValueError("Receipt line IDs must be unique.")
        counts[line_id] = quantity(line["quantity"])
    return [{"line_id": line_id, "quantity": counts[line_id]} for line_id in sorted(counts)]


class ProcurementSession:
    """Run procurement operations through the OpenVerb Python executor."""

    def __init__(self, database):
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        with self._connect(write=True) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS procurement_suppliers (
                    supplier_id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS procurement_requests (
                    sequence INTEGER PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
                    document_json TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')),
                    submitted_at TEXT NOT NULL, reviewer_id TEXT, review_reason TEXT, reviewed_at TEXT
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS procurement_orders (
                    sequence INTEGER PRIMARY KEY, order_id TEXT UNIQUE NOT NULL,
                    request_id TEXT UNIQUE NOT NULL REFERENCES procurement_requests(request_id),
                    supplier_id TEXT NOT NULL REFERENCES procurement_suppliers(supplier_id),
                    status TEXT NOT NULL CHECK(status IN ('ordered','partial','received','cancelled')),
                    received_json TEXT NOT NULL, created_at TEXT NOT NULL, cancelled_at TEXT, cancel_reason TEXT
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS procurement_receipts (
                    sequence INTEGER PRIMARY KEY, receipt_id TEXT UNIQUE NOT NULL,
                    order_id TEXT NOT NULL REFERENCES procurement_orders(order_id),
                    lines_json TEXT NOT NULL, recorded_at TEXT NOT NULL
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS procurement_receipts_order ON procurement_receipts(order_id,sequence)")
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "supplier.register": self._register_supplier, "supplier.list": self._list_suppliers,
            "purchase.request": self._request, "purchase.review": self._review,
            "purchase.get": self._get_request, "purchase.list": self._list_requests,
            "order.create": self._create_order, "order.get": self._get_order,
            "order.list": self._list_orders, "order.receive": self._receive,
            "order.receipts": self._receipts, "order.cancel": self._cancel,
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
    def _supplier(connection, supplier_id):
        require_text(supplier_id, "supplier ID")
        row = connection.execute("SELECT * FROM procurement_suppliers WHERE supplier_id=?", (supplier_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown supplier.")
        return dict(row)

    def _register_supplier(self, supplier_id, name):
        supplier = {"supplier_id": require_text(supplier_id, "supplier ID"), "name": require_text(name, "supplier name")}
        with self._connect(write=True) as connection:
            inserted = connection.execute("""
                INSERT INTO procurement_suppliers(supplier_id,name) VALUES(?,?)
                ON CONFLICT(supplier_id) DO NOTHING
            """, (supplier_id, name))
            if self._supplier(connection, supplier_id) != supplier:
                raise ValueError("Supplier ID already belongs to a different supplier.")
            return {"supplier": supplier, "created": inserted.rowcount == 1}

    def _list_suppliers(self, limit=50, offset=0):
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM procurement_suppliers ORDER BY supplier_id LIMIT ? OFFSET ?",
                                      page_arguments(limit, offset)).fetchall()
        return {"suppliers": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    @staticmethod
    def _decode_request(row):
        record = dict(row)
        document = json.loads(record.pop("document_json"))
        return {**record, **document}

    def _find_request(self, connection, request_id):
        require_text(request_id, "request ID")
        row = connection.execute("SELECT * FROM procurement_requests WHERE request_id=?", (request_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown purchase request.")
        return self._decode_request(row)

    def _request(self, request_id, requester_id, purpose, currency, minor_unit, lines):
        require_text(request_id, "request ID")
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("Expected three-letter uppercase currency code.")
        if type(minor_unit) is not int or not 0 <= minor_unit <= 6:
            raise ValueError("Minor unit must be an integer from 0 to 6.")
        normalized, total = request_lines(lines)
        document = {"requester_id": require_text(requester_id, "requester ID"), "purpose": require_text(purpose, "purpose"),
                    "currency": currency, "minor_unit": minor_unit, "lines": normalized, "total_minor": total}
        with self._connect(write=True) as connection:
            inserted = connection.execute("""
                INSERT INTO procurement_requests(request_id,document_json,status,submitted_at)
                VALUES(?,?,'pending',?) ON CONFLICT(request_id) DO NOTHING
            """, (request_id, encode(document), self._now()))
            record = self._find_request(connection, request_id)
            if any(record[key] != value for key, value in document.items()):
                raise ValueError("Request ID already belongs to a different purchase request.")
            return {"request": record, "created": inserted.rowcount == 1}

    def _review(self, request_id, reviewer_id, decision, reason):
        require_text(reviewer_id, "reviewer ID")
        require_text(reason, "review reason")
        if decision not in ("approved", "rejected"):
            raise ValueError("Decision must be approved or rejected.")
        with self._connect(write=True) as connection:
            request = self._find_request(connection, request_id)
            if request["status"] != "pending":
                if (request["status"], request["reviewer_id"], request["review_reason"]) == (decision, reviewer_id, reason):
                    return {"request": request, "changed": False}
                raise ValueError("Request has already received a review decision.")
            connection.execute("""
                UPDATE procurement_requests SET status=?,reviewer_id=?,review_reason=?,reviewed_at=? WHERE request_id=?
            """, (decision, reviewer_id, reason, self._now(), request_id))
            return {"request": self._find_request(connection, request_id), "changed": True}

    def _get_request(self, request_id):
        with self._connect() as connection:
            return {"request": self._find_request(connection, request_id)}

    def _list_requests(self, status=None, limit=50, offset=0):
        if status is not None and status not in REQUEST_STATUSES:
            raise ValueError("Unknown purchase request status.")
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT * FROM procurement_requests WHERE (? IS NULL OR status=?)
                ORDER BY sequence LIMIT ? OFFSET ?
            """, (status, status, *page_arguments(limit, offset))).fetchall()
        summaries = [self._decode_request(row) for row in rows[:limit]]
        for summary in summaries:
            summary.pop("lines")
        return {"requests": summaries, "truncated": len(rows) > limit}

    def _find_order(self, connection, order_id):
        require_text(order_id, "order ID")
        row = connection.execute("SELECT * FROM procurement_orders WHERE order_id=?", (order_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown purchase order.")
        record = dict(row)
        received = json.loads(record.pop("received_json"))
        request = self._find_request(connection, record["request_id"])
        lines = [{**line, "received_quantity": received[line["line_id"]],
                  "remaining_quantity": line["quantity"] - received[line["line_id"]]} for line in request["lines"]]
        return {**record, "currency": request["currency"], "minor_unit": request["minor_unit"],
                "total_minor": request["total_minor"], "lines": lines}

    def _create_order(self, order_id, request_id, supplier_id):
        require_text(order_id, "order ID")
        with self._connect(write=True) as connection:
            request = self._find_request(connection, request_id)
            self._supplier(connection, supplier_id)
            if request["status"] != "approved":
                raise ValueError("A purchase order requires an approved request.")
            if connection.execute("SELECT 1 FROM procurement_orders WHERE order_id=?", (order_id,)).fetchone():
                existing = self._find_order(connection, order_id)
                if (existing["request_id"], existing["supplier_id"]) != (request_id, supplier_id):
                    raise ValueError("Order ID already belongs to a different order.")
                return {"order": existing, "created": False}
            if connection.execute("SELECT 1 FROM procurement_orders WHERE request_id=?", (request_id,)).fetchone():
                raise ValueError("Purchase request already has an order.")
            counts = {line["line_id"]: 0 for line in request["lines"]}
            connection.execute("""
                INSERT INTO procurement_orders(order_id,request_id,supplier_id,status,received_json,created_at)
                VALUES(?,?,?,'ordered',?,?)
            """, (order_id, request_id, supplier_id, encode(counts), self._now()))
            return {"order": self._find_order(connection, order_id), "created": True}

    def _get_order(self, order_id):
        with self._connect() as connection:
            return {"order": self._find_order(connection, order_id)}

    def _list_orders(self, status=None, limit=50, offset=0):
        if status is not None and status not in ORDER_STATUSES:
            raise ValueError("Unknown purchase order status.")
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT order_id FROM procurement_orders WHERE (? IS NULL OR status=?)
                ORDER BY sequence LIMIT ? OFFSET ?
            """, (status, status, *page_arguments(limit, offset))).fetchall()
            summaries = [self._find_order(connection, row["order_id"]) for row in rows[:limit]]
        for summary in summaries:
            summary.pop("lines")
        return {"orders": summaries, "truncated": len(rows) > limit}

    @staticmethod
    def _receipt_record(row):
        receipt = dict(row)
        receipt["lines"] = json.loads(receipt.pop("lines_json"))
        return receipt

    def _receive(self, order_id, receipt_id, lines):
        require_text(receipt_id, "receipt ID")
        normalized = receipt_lines(lines)
        encoded = encode(normalized)
        with self._connect(write=True) as connection:
            order = self._find_order(connection, order_id)
            previous = connection.execute("SELECT * FROM procurement_receipts WHERE receipt_id=?", (receipt_id,)).fetchone()
            if previous is not None:
                if previous["order_id"] != order_id or previous["lines_json"] != encoded:
                    raise ValueError("Receipt ID already belongs to a different delivery.")
                return {"order": order, "receipt": self._receipt_record(previous), "created": False}
            if order["status"] not in ("ordered", "partial"):
                raise ValueError("Only open orders can receive goods.")
            by_id = {line["line_id"]: line for line in order["lines"]}
            counts = {line_id: line["received_quantity"] for line_id, line in by_id.items()}
            for received in normalized:
                line_id = received["line_id"]
                if line_id not in by_id or received["quantity"] > by_id[line_id]["remaining_quantity"]:
                    raise ValueError("Receipt exceeds remaining quantity or refers to an unknown line.")
                counts[line_id] += received["quantity"]
            status = "received" if all(counts[line_id] == line["quantity"] for line_id, line in by_id.items()) else "partial"
            connection.execute("""
                INSERT INTO procurement_receipts(receipt_id,order_id,lines_json,recorded_at) VALUES(?,?,?,?)
            """, (receipt_id, order_id, encoded, self._now()))
            connection.execute("UPDATE procurement_orders SET received_json=?,status=? WHERE order_id=?",
                               (encode(counts), status, order_id))
            receipt = connection.execute("SELECT * FROM procurement_receipts WHERE receipt_id=?", (receipt_id,)).fetchone()
            return {"order": self._find_order(connection, order_id), "receipt": self._receipt_record(receipt), "created": True}

    def _receipts(self, order_id, limit=50, offset=0):
        with self._connect() as connection:
            self._find_order(connection, order_id)
            rows = connection.execute("""
                SELECT * FROM procurement_receipts WHERE order_id=? ORDER BY sequence LIMIT ? OFFSET ?
            """, (order_id, *page_arguments(limit, offset))).fetchall()
        return {"receipts": [self._receipt_record(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _cancel(self, order_id, reason):
        require_text(reason, "cancellation reason")
        with self._connect(write=True) as connection:
            order = self._find_order(connection, order_id)
            if order["status"] == "cancelled" and order["cancel_reason"] == reason:
                return {"order": order, "changed": False}
            if order["status"] != "ordered":
                raise ValueError("Only orders without recorded receipts can be cancelled.")
            connection.execute("""
                UPDATE procurement_orders SET status='cancelled',cancel_reason=?,cancelled_at=? WHERE order_id=?
            """, (reason, self._now(), order_id))
            return {"order": self._find_order(connection, order_id), "changed": True}
