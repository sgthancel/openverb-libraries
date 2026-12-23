"""Persistent product families, SKU variants and exact currency prices."""

from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


MAX_AMOUNT = 9_007_199_254_740_991


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def whole(value, field, minimum, maximum=MAX_AMOUNT):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{field} must be an integer from {minimum} to {maximum}.")
    return value


def page_arguments(limit, offset):
    return whole(limit, "Limit", 1, 1000) + 1, whole(offset, "Offset", 0)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def product_fields(title, description, categories, active):
    if not isinstance(description, str):
        raise ValueError("Description must be a string.")
    if not isinstance(categories, list) or len(categories) > 100:
        raise ValueError("Provide up to 100 category strings.")
    categories = [require_text(category, "category") for category in categories]
    if len(set(categories)) != len(categories):
        raise ValueError("Categories must be unique.")
    if type(active) is not bool:
        raise ValueError("Active must be a boolean.")
    return {"title": require_text(title, "title"), "description": description,
            "categories": sorted(categories), "active": active}


def variant_fields(attributes, active):
    if not isinstance(attributes, dict) or len(attributes) > 100:
        raise ValueError("Provide an object with up to 100 variant attributes.")
    if type(active) is not bool:
        raise ValueError("Active must be a boolean.")
    return {"attributes": {require_text(key, "attribute name"): require_text(value, "attribute value")
                           for key, value in sorted(attributes.items())}, "active": active}


def currency_code(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{3}", value):
        raise ValueError("Expected a three-letter uppercase currency code.")
    return value


def revision_change(current, desired, expected_revision):
    """Check a compare-and-set update, allowing an exact immediately repeated update."""
    revision = current["revision"]
    same = all(current[key] == value for key, value in desired.items())
    if same and revision in (expected_revision, expected_revision + 1):
        return False
    if revision != expected_revision:
        raise ValueError("Revision conflict. Read the current record and submit a new update.")
    whole(revision + 1, "Next revision", 1)
    return True


class CatalogSession:
    """Bind Product Catalog verbs to a host-selected SQLite database."""

    def __init__(self, database):
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS catalog_products (
                    product_id TEXT PRIMARY KEY NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    categories_json TEXT NOT NULL,
                    active INTEGER NOT NULL CHECK(active IN (0, 1)),
                    revision INTEGER NOT NULL CHECK(revision > 0)
                );
                CREATE TABLE IF NOT EXISTS catalog_variants (
                    sku TEXT PRIMARY KEY NOT NULL,
                    product_id TEXT NOT NULL REFERENCES catalog_products(product_id),
                    attributes_json TEXT NOT NULL,
                    active INTEGER NOT NULL CHECK(active IN (0, 1)),
                    revision INTEGER NOT NULL CHECK(revision > 0),
                    UNIQUE(product_id, attributes_json)
                );
                CREATE INDEX IF NOT EXISTS catalog_variants_product ON catalog_variants(product_id, sku);
                CREATE TABLE IF NOT EXISTS catalog_currencies (
                    currency TEXT PRIMARY KEY NOT NULL,
                    minor_unit INTEGER NOT NULL CHECK(minor_unit BETWEEN 0 AND 6)
                );
                CREATE TABLE IF NOT EXISTS catalog_prices (
                    sku TEXT NOT NULL REFERENCES catalog_variants(sku),
                    currency TEXT NOT NULL REFERENCES catalog_currencies(currency),
                    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor) = 'integer' AND amount_minor >= 0),
                    revision INTEGER NOT NULL CHECK(revision > 0),
                    PRIMARY KEY(sku, currency)
                );
            """)
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "catalog.product.register": self._register_product,
            "catalog.product.update": self._update_product,
            "catalog.product.get": self._get_product,
            "catalog.product.list": self._list_products,
            "catalog.variant.register": self._register_variant,
            "catalog.variant.update": self._update_variant,
            "catalog.variant.get": self._get_variant,
            "catalog.variant.list": self._list_variants,
            "catalog.price.set": self._set_price,
            "catalog.price.get": self._get_price,
            "catalog.price.list": self._list_prices,
            "catalog.offer.get": self._get_offer,
        }.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @contextmanager
    def _connect(self, *, write=False):
        connection = sqlite3.connect(self._database, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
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
        return self._executor.execute(action)

    @staticmethod
    def _product_record(row):
        product = dict(row)
        product["categories"] = json.loads(product.pop("categories_json"))
        product["active"] = bool(product["active"])
        return product

    @staticmethod
    def _variant_record(row):
        variant = dict(row)
        variant["attributes"] = json.loads(variant.pop("attributes_json"))
        variant["active"] = bool(variant["active"])
        return variant

    def _product(self, connection, product_id):
        require_text(product_id, "product ID")
        row = connection.execute("SELECT * FROM catalog_products WHERE product_id=?", (product_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown catalog product.")
        return self._product_record(row)

    def _variant(self, connection, sku):
        require_text(sku, "SKU")
        row = connection.execute("SELECT * FROM catalog_variants WHERE sku=?", (sku,)).fetchone()
        if row is None:
            raise ValueError("Unknown catalog SKU.")
        return self._variant_record(row)

    @staticmethod
    def _price_row(connection, sku, currency):
        return connection.execute("""
            SELECT p.sku, p.currency, c.minor_unit, p.amount_minor, p.revision
            FROM catalog_prices p JOIN catalog_currencies c USING(currency)
            WHERE p.sku=? AND p.currency=?
        """, (sku, currency)).fetchone()

    def _price(self, connection, sku, currency):
        self._variant(connection, sku)
        row = self._price_row(connection, sku, currency_code(currency))
        if row is None:
            raise ValueError("No catalog price for this SKU and currency.")
        return dict(row)

    def _register_product(self, product_id, title, description, categories):
        require_text(product_id, "product ID")
        fields = product_fields(title, description, categories, True)
        with self._connect(write=True) as connection:
            cursor = connection.execute("""
                INSERT INTO catalog_products VALUES (?, ?, ?, ?, 1, 1) ON CONFLICT(product_id) DO NOTHING
            """, (product_id, fields["title"], fields["description"], encode(fields["categories"])))
            product = self._product(connection, product_id)
            if any(product[key] != value for key, value in fields.items()):
                raise ValueError("Product ID already belongs to a different catalog record.")
            return {"product": product, "created": cursor.rowcount == 1}

    def _update_product(self, product_id, expected_revision, title, description, categories, active):
        whole(expected_revision, "Expected revision", 1)
        fields = product_fields(title, description, categories, active)
        with self._connect(write=True) as connection:
            current = self._product(connection, product_id)
            changed = revision_change(current, fields, expected_revision)
            if changed:
                connection.execute("""
                    UPDATE catalog_products SET title=?, description=?, categories_json=?, active=?, revision=revision+1
                    WHERE product_id=?
                """, (fields["title"], fields["description"], encode(fields["categories"]), active, product_id))
            return {"product": self._product(connection, product_id), "changed": changed}

    def _get_product(self, product_id):
        with self._connect() as connection:
            return {"product": self._product(connection, product_id)}

    def _list_products(self, query=None, category=None, active=None, limit=50, offset=0):
        if query is not None:
            require_text(query, "query")
        if category is not None:
            require_text(category, "category")
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT * FROM catalog_products
                WHERE (? IS NULL OR instr(lower(title), lower(?)) > 0 OR instr(lower(description), lower(?)) > 0)
                  AND (? IS NULL OR EXISTS (SELECT 1 FROM json_each(categories_json) WHERE value=?))
                  AND (? IS NULL OR active=?)
                ORDER BY product_id LIMIT ? OFFSET ?
            """, (query, query, query, category, category, active, active, *page_arguments(limit, offset))).fetchall()
            return {"products": [self._product_record(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    @staticmethod
    def _check_attributes(connection, product_id, sku, attributes):
        row = connection.execute("""
            SELECT sku FROM catalog_variants WHERE product_id=? AND attributes_json=? AND sku<>?
        """, (product_id, encode(attributes), sku)).fetchone()
        if row is not None:
            raise ValueError("The product already has a variant with these attributes.")

    def _register_variant(self, product_id, sku, attributes):
        require_text(sku, "SKU")
        fields = variant_fields(attributes, True)
        with self._connect(write=True) as connection:
            self._product(connection, product_id)
            existing = connection.execute("SELECT * FROM catalog_variants WHERE sku=?", (sku,)).fetchone()
            if existing is not None:
                variant = self._variant_record(existing)
                if variant["product_id"] != product_id or any(variant[key] != value for key, value in fields.items()):
                    raise ValueError("SKU already belongs to a different catalog variant.")
                return {"variant": variant, "created": False}
            self._check_attributes(connection, product_id, sku, fields["attributes"])
            connection.execute("INSERT INTO catalog_variants VALUES (?, ?, ?, 1, 1)",
                               (sku, product_id, encode(fields["attributes"])))
            return {"variant": self._variant(connection, sku), "created": True}

    def _update_variant(self, sku, expected_revision, attributes, active):
        whole(expected_revision, "Expected revision", 1)
        fields = variant_fields(attributes, active)
        with self._connect(write=True) as connection:
            current = self._variant(connection, sku)
            changed = revision_change(current, fields, expected_revision)
            if changed:
                self._check_attributes(connection, current["product_id"], sku, fields["attributes"])
                connection.execute("""
                    UPDATE catalog_variants SET attributes_json=?, active=?, revision=revision+1 WHERE sku=?
                """, (encode(fields["attributes"]), active, sku))
            return {"variant": self._variant(connection, sku), "changed": changed}

    def _get_variant(self, sku):
        with self._connect() as connection:
            return {"variant": self._variant(connection, sku)}

    def _list_variants(self, product_id=None, active=None, limit=50, offset=0):
        with self._connect() as connection:
            if product_id is not None:
                self._product(connection, product_id)
            rows = connection.execute("""
                SELECT * FROM catalog_variants WHERE (? IS NULL OR product_id=?) AND (? IS NULL OR active=?)
                ORDER BY sku LIMIT ? OFFSET ?
            """, (product_id, product_id, active, active, *page_arguments(limit, offset))).fetchall()
            return {"variants": [self._variant_record(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _set_price(self, sku, currency, minor_unit, amount_minor, expected_revision):
        currency_code(currency)
        whole(minor_unit, "Minor unit", 0, 6)
        whole(amount_minor, "Price in minor units", 0)
        whole(expected_revision, "Expected revision", 0)
        with self._connect(write=True) as connection:
            self._variant(connection, sku)
            connection.execute("INSERT INTO catalog_currencies VALUES (?, ?) ON CONFLICT(currency) DO NOTHING",
                               (currency, minor_unit))
            precision = connection.execute("SELECT minor_unit FROM catalog_currencies WHERE currency=?", (currency,)).fetchone()
            if precision["minor_unit"] != minor_unit:
                raise ValueError("Currency already has a different minor unit in this catalog.")
            current = self._price_row(connection, sku, currency)
            if current is None:
                if expected_revision != 0:
                    raise ValueError("A new price requires expected revision 0.")
                connection.execute("INSERT INTO catalog_prices VALUES (?, ?, ?, 1)", (sku, currency, amount_minor))
                changed = True
            else:
                changed = revision_change(dict(current), {"amount_minor": amount_minor}, expected_revision)
                if changed:
                    connection.execute("""
                        UPDATE catalog_prices SET amount_minor=?, revision=revision+1 WHERE sku=? AND currency=?
                    """, (amount_minor, sku, currency))
            return {"price": self._price(connection, sku, currency), "changed": changed}

    def _get_price(self, sku, currency):
        with self._connect() as connection:
            return {"price": self._price(connection, sku, currency)}

    def _list_prices(self, sku, limit=50, offset=0):
        with self._connect() as connection:
            self._variant(connection, sku)
            rows = connection.execute("""
                SELECT p.sku, p.currency, c.minor_unit, p.amount_minor, p.revision
                FROM catalog_prices p JOIN catalog_currencies c USING(currency) WHERE p.sku=?
                ORDER BY p.currency LIMIT ? OFFSET ?
            """, (sku, *page_arguments(limit, offset))).fetchall()
            return {"prices": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _get_offer(self, sku, currency):
        with self._connect() as connection:
            variant = self._variant(connection, sku)
            product = self._product(connection, variant["product_id"])
            price = self._price(connection, sku, currency)
            return {"product": product, "variant": variant, "price": price, "active": product["active"] and variant["active"]}
