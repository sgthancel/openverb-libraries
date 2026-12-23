"""Verify every Product Catalog verb against the installed package and real SQLite."""

from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_product_catalog import load_manifest
from openverb_product_catalog.catalog import CatalogSession, MAX_AMOUNT


def main():
    with TemporaryDirectory() as directory:
        database = Path(directory) / "catalog.sqlite"
        catalog = CatalogSession(database)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = catalog.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = catalog.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        shirt = {"product_id": "shirt", "title": "Cotton shirt", "description": "Everyday 100% cotton", "categories": ["clothing", "tops"]}
        assert execute("catalog.product.register", **shirt)["created"]
        assert not execute("catalog.product.register", **{**shirt, "categories": ["tops", "clothing"]})["created"]
        error("catalog.product.register", **{**shirt, "title": "Different shirt"})
        error("catalog.product.register", **{**shirt, "product_id": "duplicate", "categories": ["tops", "tops"]})
        hat = {"product_id": "hat", "title": "Hat", "description": "Reusable cap", "categories": ["clothing"]}
        execute("catalog.product.register", **hat)
        assert execute("catalog.product.list", limit=1)["truncated"]
        assert execute("catalog.product.list", limit=1, offset=1)["products"][0]["product_id"] == "shirt"
        assert len(execute("catalog.product.list", category="clothing")["products"]) == 2
        assert execute("catalog.product.list", category="tops", query="COTTON")["products"][0]["product_id"] == "shirt"
        assert len(execute("catalog.product.list", query="%")["products"]) == 1
        error("catalog.product.list", limit=True)
        error("catalog.product.list", limit=1001)
        error("catalog.product.get", product_id="missing")

        red = {"product_id": "shirt", "sku": "shirt-red-m", "attributes": {"color": "red", "size": "M"}}
        assert execute("catalog.variant.register", **red)["created"]
        assert not execute("catalog.variant.register", **{**red, "attributes": {"size": "M", "color": "red"}})["created"]
        error("catalog.variant.register", **{**red, "sku": "duplicate-red"})
        error("catalog.variant.register", **{**red, "product_id": "hat"})
        error("catalog.variant.register", product_id="shirt", sku="invalid", attributes={"color": 3})
        blue = {"product_id": "shirt", "sku": "shirt-blue-m", "attributes": {"color": "blue", "size": "M"}}
        execute("catalog.variant.register", **blue)
        execute("catalog.variant.register", product_id="hat", sku="hat-standard", attributes={})
        error("catalog.variant.register", product_id="hat", sku="hat-duplicate", attributes={})
        assert execute("catalog.variant.list", product_id="shirt", limit=1)["truncated"]
        assert execute("catalog.variant.get", sku=red["sku"])["variant"]["attributes"] == red["attributes"]

        first = {"sku": red["sku"], "currency": "USD", "minor_unit": 2, "amount_minor": 1999, "expected_revision": 0}
        assert execute("catalog.price.set", **first)["changed"]
        assert not execute("catalog.price.set", **first)["changed"]
        error("catalog.price.set", **{**first, "amount_minor": 2000})
        error("catalog.price.set", **{**first, "sku": blue["sku"], "minor_unit": 0})
        error("catalog.price.set", **{**first, "currency": "usd"})
        error("catalog.price.set", **{**first, "amount_minor": True})
        error("catalog.price.set", **{**first, "amount_minor": MAX_AMOUNT + 1})
        error("catalog.price.set", **{**first, "amount_minor": -1})
        execute("catalog.price.set", **{**first, "currency": "JPY", "minor_unit": 0, "amount_minor": 2500})
        execute("catalog.price.set", **{**first, "sku": blue["sku"], "amount_minor": 0})
        assert execute("catalog.price.list", sku=red["sku"], limit=1)["truncated"]
        assert len(execute("catalog.price.list", sku=red["sku"])["prices"]) == 2
        assert execute("catalog.price.get", sku=red["sku"], currency="JPY")["price"]["minor_unit"] == 0
        error("catalog.price.get", sku=red["sku"], currency="EUR")
        new_price = {**first, "amount_minor": 2499, "expected_revision": 1}
        assert execute("catalog.price.set", **new_price)["price"]["revision"] == 2
        assert not execute("catalog.price.set", **new_price)["changed"]
        error("catalog.price.set", **{**new_price, "amount_minor": 2599})
        offer = execute("catalog.offer.get", sku=red["sku"], currency="USD")
        assert offer["active"] and offer["price"]["amount_minor"] == 2499
        assert offer["product"]["product_id"] == "shirt" and offer["variant"]["sku"] == red["sku"]

        update = {**shirt, "description": "Updated description", "active": True, "expected_revision": 1}
        assert execute("catalog.product.update", **update)["changed"]
        assert not execute("catalog.product.update", **update)["changed"]
        error("catalog.product.update", **{**update, "description": "Stale revision"})
        error("catalog.variant.update", sku=blue["sku"], expected_revision=1, attributes=red["attributes"], active=True)
        inactive = {"sku": red["sku"], "expected_revision": 1, "attributes": red["attributes"], "active": False}
        assert execute("catalog.variant.update", **inactive)["changed"]
        assert not execute("catalog.variant.update", **inactive)["changed"]
        assert not execute("catalog.offer.get", sku=red["sku"], currency="USD")["active"]
        assert execute("catalog.variant.list", product_id="shirt", active=True)["variants"][0]["sku"] == blue["sku"]
        execute("catalog.product.update", **{**update, "expected_revision": 2, "active": False})
        assert not execute("catalog.offer.get", sku=blue["sku"], currency="USD")["active"]
        catalog = CatalogSession(database)
        assert execute("catalog.product.get", product_id="shirt")["product"]["revision"] == 3
        assert execute("catalog.price.get", sku=red["sku"], currency="USD")["price"]["amount_minor"] == 2499
        assert len(execute("catalog.product.list", active=True)["products"]) == 1
        print("Product Catalog installed-package demo passed: product metadata, variant identity, exact prices, revisions and persistent offers.")


if __name__ == "__main__":
    main()
