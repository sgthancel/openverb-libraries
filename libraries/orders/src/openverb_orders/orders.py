"""Persistent orders with catalog snapshots and retry-safe per-line fulfillment."""

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from openverb import create_executor, load_library
from . import load_manifest

MAX_AMOUNT = 9_007_199_254_740_991


def text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def integer(value, field, minimum=1, maximum=MAX_AMOUNT):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"Invalid {field}.")
    return value


def invoke(executor, verb, **params):
    result = executor({"verb": verb, "params": params})
    if result.get("status") != "success":
        raise ValueError(f"{verb} failed: {result.get('error_message', result)}")
    return result["data"]


class OrdersSession:
    """Bind orders to persistent storage and host-selected catalog and inventory executors."""

    def __init__(self, database, *, catalog, inventory):
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent orders database.")
        self._database = Path(database).absolute()
        self._catalog = catalog
        self._inventory = inventory
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY, request_json TEXT NOT NULL,
                record_json TEXT NOT NULL
            )""")
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "create": self._create, "get": self._get, "list": self._list,
            "confirm": self._confirm, "fulfill": self._fulfill, "cancel": self._cancel,
        }.items():
            verb = "orders." + name
            self._executor.register(verb, self._wrap(verb, handler))

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self._database, timeout=30)
        try:
            conn.execute("BEGIN IMMEDIATE")
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _wrap(verb, handler):
        def run(params):
            return {"verb": verb, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        return self._executor.execute(action)

    @staticmethod
    def _read(conn, order_id):
        row = conn.execute("SELECT record_json FROM orders WHERE order_id=?", (order_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown order.")
        return json.loads(row[0])

    @staticmethod
    def _save(conn, order):
        conn.execute("UPDATE orders SET record_json=? WHERE order_id=?",
                     (json.dumps(order), order["order_id"]))

    def _create(self, order_id, customer_id, currency, location_id, lines):
        for value, field in ((order_id,"order ID"), (customer_id,"customer ID"), (location_id,"location")):
            text(value, field)
        if not isinstance(currency, str) or not re.fullmatch("[A-Z]{3}", currency):
            raise ValueError("Expected uppercase currency code.")
        if not isinstance(lines,list) or not 1 <= len(lines) <= 100:
            raise ValueError("Expected 1 to 100 order lines.")
        requested = {}
        for line in lines:
            if not isinstance(line,dict) or set(line) != {"sku","quantity"}:
                raise ValueError("Each line must have SKU and quantity.")
            sku = text(line["sku"],"SKU")
            if sku in requested:
                raise ValueError("Duplicate SKU.")
            requested[sku] = integer(line["quantity"],"quantity")
        request = json.dumps([customer_id,currency,location_id,requested],sort_keys=True)
        with self._connect() as conn:
            existing = conn.execute("SELECT request_json,record_json FROM orders WHERE order_id=?",(order_id,)).fetchone()
            if existing:
                if existing[0] != request:
                    raise ValueError("Order ID already belongs to another request.")
                return {"order":json.loads(existing[1]),"created":False}
            snapshots = []
            total = 0
            minor_unit = None
            for sku,quantity in sorted(requested.items()):
                offer = invoke(self._catalog,"catalog.offer.get",sku=sku,currency=currency)
                if not offer["active"]:
                    raise ValueError("Inactive catalog offer.")
                price = offer["price"]
                if minor_unit is not None and minor_unit != price["minor_unit"]:
                    raise ValueError("Inconsistent currency minor units.")
                minor_unit = price["minor_unit"]
                amount = integer(price["amount_minor"],"unit price",0)
                subtotal = integer(amount * quantity,"line total",0)
                total = integer(total + subtotal,"order total",0)
                balance = invoke(self._inventory,"inventory.balance",sku=sku,location_id=location_id)
                if not balance["balances"]:
                    raise ValueError("Unknown inventory location.")
                snapshots.append({"sku":sku,"quantity":quantity,"title":offer["product"]["title"],
                                  "product_id":offer["product"]["product_id"],"price_revision":price["revision"],
                                  "unit_amount_minor":amount,"subtotal_minor":subtotal,
                                  "unit":balance["unit"],"fulfilled":False})
            order = {"order_id":order_id,"customer_id":customer_id,"currency":currency,
                     "minor_unit":minor_unit,"location_id":location_id,"lines":snapshots,
                     "total_minor":total,"status":"draft"}
            conn.execute("INSERT INTO orders VALUES (?,?,?)",(order_id,request,json.dumps(order)))
            return {"order":order,"created":True}

    def _get(self, order_id):
        with self._connect() as conn:
            return {"order":self._read(conn,order_id)}

    def _list(self, limit=50, offset=0):
        integer(limit,"limit",1,1000)
        integer(offset,"offset",0)
        with self._connect() as conn:
            rows = conn.execute("SELECT record_json FROM orders ORDER BY order_id LIMIT ? OFFSET ?",(limit+1,offset)).fetchall()
            return {"orders":[json.loads(row[0]) for row in rows[:limit]],"truncated":len(rows)>limit}

    def _confirm(self, order_id):
        with self._connect() as conn:
            order = self._read(conn,order_id)
            if order["status"] == "confirmed":
                return {"order":order}
            if order["status"] != "draft":
                raise ValueError("Only draft orders can be confirmed.")
            for line in order["lines"]:
                balance = invoke(self._inventory,"inventory.balance",sku=line["sku"],location_id=order["location_id"])
                if balance["balances"][0]["quantity"] < line["quantity"]:
                    raise ValueError("Insufficient stock.")
            order["status"] = "confirmed"
            self._save(conn,order)
            return {"order":order}

    def _fulfill(self, order_id):
        # Commit the in-progress state before any external stock mutation.
        with self._connect() as conn:
            order = self._read(conn,order_id)
            if order["status"] == "fulfilled":
                return {"order":order}
            if order["status"] not in ("confirmed","fulfilling"):
                raise ValueError("Only confirmed orders can be fulfilled.")
            order["status"] = "fulfilling"
            self._save(conn,order)
        for index in range(len(order["lines"])):
            with self._connect() as conn:
                order = self._read(conn,order_id)
                line = order["lines"][index]
                if line["fulfilled"]:
                    continue
                identity = json.dumps([order_id,line["sku"]],ensure_ascii=True,separators=(",",":"))
                movement_id = "orders:" + hashlib.sha256(identity.encode()).hexdigest()
                invoke(self._inventory,"inventory.move",movement_id=movement_id,sku=line["sku"],
                       quantity=line["quantity"],source=order["location_id"],reason="Order fulfillment")
                line["fulfilled"] = True
                line["movement_id"] = movement_id
                self._save(conn,order)
        with self._connect() as conn:
            order = self._read(conn,order_id)
            order["status"] = "fulfilled"
            self._save(conn,order)
            return {"order":order}

    def _cancel(self, order_id):
        with self._connect() as conn:
            order = self._read(conn,order_id)
            if order["status"] not in ("draft","confirmed","cancelled"):
                raise ValueError("Cannot cancel after fulfillment starts.")
            order["status"] = "cancelled"
            self._save(conn,order)
            return {"order":order}
