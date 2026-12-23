# OpenVerb Product Catalog

Manage product descriptions, categories, SKU variants and exact currency prices in a host-selected SQLite database. Product Catalog works independently with Python Core 0.2 and shares exact SKU identifiers with Inventory.

## Install

```sh
python -m pip install openverb-product-catalog
```

```python
from openverb_product_catalog.catalog import CatalogSession

catalog = CatalogSession("catalog.sqlite")

def execute(verb, **params):
    result = catalog.execute({"verb": verb, "params": params})
    if result["status"] != "success":
        raise RuntimeError(result["error_message"])
    return result["data"]

execute("catalog.product.register", product_id="mug", title="Ceramic mug",
        description="Reusable ceramic mug", categories=["drinkware"])
execute("catalog.variant.register", product_id="mug", sku="mug-blue",
        attributes={"color": "blue"})
execute("catalog.price.set", sku="mug-blue", currency="USD", minor_unit=2,
        amount_minor=1250, expected_revision=0)
print(execute("catalog.offer.get", sku="mug-blue", currency="USD"))
```

## Verbs

| Verb | Behavior |
| --- | --- |
| `catalog.product.register` | Register a product family with title, description and category labels. |
| `catalog.product.update` | Replace metadata and active status using the expected revision. |
| `catalog.product.get` | Read a product family by identifier. |
| `catalog.product.list` | List product families with literal text, exact category and activity filters. |
| `catalog.variant.register` | Assign a unique SKU and attributes to a product family. |
| `catalog.variant.update` | Replace attributes and active status using the expected revision. |
| `catalog.variant.get` | Read a variant by exact SKU. |
| `catalog.variant.list` | List variants, optionally by product and activity. |
| `catalog.price.set` | Create or update an exact SKU price in a specified currency using the expected revision. |
| `catalog.price.get` | Read a SKU price in one currency. |
| `catalog.price.list` | List the current prices for a SKU by currency. |
| `catalog.offer.get` | Read product, variant and price in one consistent catalog snapshot. |

Product IDs, SKU identities and their family associations are immutable. Each product has at most one variant for any exact set of attributes, independent of attribute ordering. An empty attribute object represents a simple SKU. Category labels and attributes are case-sensitive; product text search performs literal SQLite case-insensitive matching (ASCII case folding). Lists use stable identifier ordering and accept limit (1–1000) and offset. Product and variant registration retries return the existing record when its current fields match; conflicting registration is rejected.

Products and variants begin at revision 1. Price creation takes `expected_revision=0`; subsequent updates use the current revision. A change advances the revision, and an immediately repeated identical update returns the existing record without another change. Stale conflicting updates are rejected. SQLite write transactions serialize revision checks and updates across sessions. The owner can deactivate products or variants without deleting or changing their SKU identities. The offer's `active` flag requires both the product and variant to be active.

Prices are nonnegative whole currency minor units up to 9,007,199,254,740,991. Supply a three-letter uppercase currency code and its precision from 0 to 6 decimal places. The first price in a currency establishes its precision for the catalog. Later prices must use the same precision. Each SKU may have one current price per currency. A zero price is valid. Currency conversion, historical price lists, stock and transactional orders are separate domain responsibilities.

## Inventory integration

Install Inventory independently when stock is needed. Inventory owns stock quantities, base units and warehouse movement history. Catalog owns display metadata, options, activity and current pricing. The shared identifier is the exact, case-sensitive SKU. Register matching SKUs in the two databases using the host's own workflow; a SKU may exist in either system independently. Catalog edits never modify the Inventory registration or quantities.

```sh
python -m pip install openverb-inventory==0.1.1
python libraries/product-catalog/examples/inventory_integration.py
```

The example reads a catalog offer and an Inventory balance through two governed runtimes and joins the results by SKU. The host can combine the separate snapshots for a storefront or purchasing screen. Stock changes and price updates commit separately. Re-read both values before a transactional order if stock or pricing must be current.

## Governed execution and MCP

Bind the public catalog session to the Python Core 0.2 runtime. The manifest declares the effects of all write verbs, enabling a host to implement permission and human review policies. This example permits reads and denies writes:

```python
from openverb import create_runtime
from openverb_product_catalog import load_manifest

def policy(verb, actor, context):
    if not verb["effects"]:
        return {"decision": "allow", "reasons": ["read_only"]}
    return {"decision": "deny", "reasons": ["write_forbidden"],
            "code": "FORBIDDEN", "message": "Writes are disabled."}

runtime = create_runtime(load_manifest(), executor=catalog.execute, policy=policy)
response = runtime.execute({
    "verbId": "catalog.offer.get",
    "args": {"sku": "mug-blue", "currency": "USD"},
    "actor": {"id": "storefront", "type": "service"},
    "context": {"tenantId": "shop"},
})
print(response["receipt"])
```

Hosts can require exact approvals for writes using `ApprovalStore` and `requires_approval`. The published `openverb-mcp` bridge accepts the same runtime, an explicit public verb allowlist and a host-owned actor. Authentication, approval decisions, deployment and backup are host responsibilities.

## Tests

Requires Python 3.11 or newer and OpenVerb Core 0.2. The installed-package demo covers all 12 verbs. The integration suite additionally uses published Inventory 0.1.1 and MCP 0.1.0 for shared SKU behavior, concurrent updates, exact approvals, receipt validation and MCP tool calls.

```sh
python -m pip install openverb==0.2.0 openverb-inventory==0.1.1 openverb-mcp==0.1.0
python -m pip install ./libraries/product-catalog
python libraries/product-catalog/examples/demo.py
python libraries/product-catalog/examples/inventory_integration.py
python -m unittest discover -s libraries/product-catalog/tests -v
```
