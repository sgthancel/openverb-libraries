"""Manage host-owned inventory with atomic movements and persistent balances."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


MAX_QUANTITY = 9_007_199_254_740_991


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def page_arguments(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("Limit must be an integer from 1 to 1000.")
    if type(offset) is not int or not 0 <= offset <= MAX_QUANTITY:
        raise ValueError("Offset must be a nonnegative integer.")
    return limit + 1, offset


class InventorySession:
    """Provide one inventory database through the OpenVerb executor."""

    def __init__(self, database):
        if str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS inventory_products (
                    sku TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL,
                    unit TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS inventory_locations (
                    location_id TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS inventory_balances (
                    sku TEXT NOT NULL REFERENCES inventory_products(sku),
                    location_id TEXT NOT NULL REFERENCES inventory_locations(location_id),
                    quantity INTEGER NOT NULL CHECK(typeof(quantity) = 'integer' AND quantity >= 0),
                    PRIMARY KEY (sku, location_id)
                );
                CREATE TABLE IF NOT EXISTS inventory_movements (
                    sequence INTEGER PRIMARY KEY,
                    movement_id TEXT UNIQUE NOT NULL,
                    sku TEXT NOT NULL REFERENCES inventory_products(sku),
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    reason TEXT NOT NULL,
                    source TEXT REFERENCES inventory_locations(location_id),
                    destination TEXT REFERENCES inventory_locations(location_id),
                    source_after INTEGER,
                    destination_after INTEGER,
                    recorded_at TEXT NOT NULL,
                    CHECK(source IS NOT NULL OR destination IS NOT NULL),
                    CHECK(source IS NULL OR destination IS NULL OR source <> destination)
                );
                CREATE INDEX IF NOT EXISTS inventory_movements_sku
                ON inventory_movements(sku, sequence);
            """)
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "inventory.register_product": self._register_product,
            "inventory.register_location": self._register_location,
            "inventory.list_products": self._list_products,
            "inventory.list_locations": self._list_locations,
            "inventory.balance": self._balance,
            "inventory.move": self._move,
            "inventory.history": self._history,
        }.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @contextmanager
    def _connect(self, *, write=False):
        connection = sqlite3.connect(self._database, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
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

    def _register_product(self, sku, name, unit):
        product = {"sku": require_text(sku, "SKU"), "name": require_text(name, "name"),
                   "unit": require_text(unit, "base unit")}
        with self._connect(write=True) as connection:
            cursor = connection.execute(
                "INSERT INTO inventory_products(sku,name,unit) VALUES (?,?,?) ON CONFLICT(sku) DO NOTHING",
                (sku, name, unit),
            )
            existing = connection.execute("SELECT * FROM inventory_products WHERE sku=?", (sku,)).fetchone()
            if dict(existing) != product:
                raise ValueError("SKU already belongs to a different product.")
            return {"product": product, "created": cursor.rowcount == 1}

    def _register_location(self, location_id, name):
        location = {"location_id": require_text(location_id, "location ID"), "name": require_text(name, "name")}
        with self._connect(write=True) as connection:
            cursor = connection.execute(
                "INSERT INTO inventory_locations(location_id,name) VALUES (?,?) ON CONFLICT(location_id) DO NOTHING",
                (location_id, name),
            )
            existing = connection.execute(
                "SELECT * FROM inventory_locations WHERE location_id=?", (location_id,)
            ).fetchone()
            if dict(existing) != location:
                raise ValueError("Location ID already belongs to a different location.")
            return {"location": location, "created": cursor.rowcount == 1}

    def _list_products(self, limit=50, offset=0):
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM inventory_products ORDER BY sku LIMIT ? OFFSET ?", page_arguments(limit, offset)
            ).fetchall()
        return {"products": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _list_locations(self, limit=50, offset=0):
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM inventory_locations ORDER BY location_id LIMIT ? OFFSET ?", page_arguments(limit, offset)
            ).fetchall()
        return {"locations": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    @staticmethod
    def _product(connection, sku):
        require_text(sku, "SKU")
        row = connection.execute("SELECT * FROM inventory_products WHERE sku=?", (sku,)).fetchone()
        if row is None:
            raise ValueError("Unknown product SKU.")
        return row

    @staticmethod
    def _location(connection, location_id):
        require_text(location_id, "location ID")
        if connection.execute("SELECT 1 FROM inventory_locations WHERE location_id=?", (location_id,)).fetchone() is None:
            raise ValueError("Unknown stock location.")

    @staticmethod
    def _quantity(connection, sku, location_id):
        row = connection.execute(
            "SELECT quantity FROM inventory_balances WHERE sku=? AND location_id=?", (sku, location_id)
        ).fetchone()
        return row["quantity"] if row else 0

    def _balance(self, sku, location_id=None, limit=50, offset=0):
        page = page_arguments(limit, offset)
        with self._connect() as connection:
            product = self._product(connection, sku)
            if location_id is not None:
                self._location(connection, location_id)
            rows = connection.execute("""
                SELECT l.location_id, l.name, COALESCE(b.quantity,0) AS quantity
                FROM inventory_locations l
                LEFT JOIN inventory_balances b ON b.location_id=l.location_id AND b.sku=?
                WHERE (? IS NULL OR l.location_id=?)
                ORDER BY l.location_id LIMIT ? OFFSET ?
            """, (sku, location_id, location_id, *page)).fetchall()
        return {"sku": sku, "unit": product["unit"], "balances": [dict(row) for row in rows[:limit]],
                "truncated": len(rows) > limit}

    def _move(self, movement_id, sku, quantity, reason, source=None, destination=None):
        require_text(movement_id, "movement ID")
        require_text(sku, "SKU")
        require_text(reason, "reason")
        if type(quantity) is not int or not 1 <= quantity <= MAX_QUANTITY:
            raise ValueError("Quantity must be a positive whole number of base units.")
        if source is None and destination is None or source is not None and source == destination:
            raise ValueError("Choose a source, a destination, or two different locations.")
        for location in (source, destination):
            if location is not None:
                require_text(location, "location")
        identity = {"movement_id": movement_id, "sku": sku, "quantity": quantity, "reason": reason,
                    "source": source, "destination": destination}
        with self._connect(write=True) as connection:
            previous = connection.execute(
                "SELECT * FROM inventory_movements WHERE movement_id=?", (movement_id,)
            ).fetchone()
            if previous is not None:
                if any(previous[key] != value for key, value in identity.items()):
                    raise ValueError("Movement ID already belongs to a different movement.")
                return {"movement": dict(previous), "created": False}
            self._product(connection, sku)
            after = {"source_after": None, "destination_after": None}
            for field, location, delta in (("source_after", source, -quantity),
                                           ("destination_after", destination, quantity)):
                if location is None:
                    continue
                self._location(connection, location)
                balance = self._quantity(connection, sku, location) + delta
                if balance < 0:
                    raise ValueError("Insufficient stock at source location.")
                if balance > MAX_QUANTITY:
                    raise ValueError("Destination stock would exceed the supported quantity.")
                connection.execute("""
                    INSERT INTO inventory_balances(sku,location_id,quantity) VALUES (?,?,?)
                    ON CONFLICT(sku,location_id) DO UPDATE SET quantity=excluded.quantity
                """, (sku, location, balance))
                after[field] = balance
            recorded_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            cursor = connection.execute("""
                INSERT INTO inventory_movements(movement_id,sku,quantity,reason,source,destination,
                                                source_after,destination_after,recorded_at)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (movement_id, sku, quantity, reason, source, destination,
                  after["source_after"], after["destination_after"], recorded_at))
            movement = {"sequence": cursor.lastrowid, **identity, **after, "recorded_at": recorded_at}
            return {"movement": movement, "created": True}

    def _history(self, sku=None, limit=50, offset=0):
        page = page_arguments(limit, offset)
        with self._connect() as connection:
            if sku is not None:
                self._product(connection, sku)
            rows = connection.execute("""
                SELECT * FROM inventory_movements WHERE (? IS NULL OR sku=?)
                ORDER BY sequence LIMIT ? OFFSET ?
            """, (sku, sku, *page)).fetchall()
        return {"movements": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}
