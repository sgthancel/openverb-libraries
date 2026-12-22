# Purchasing reference application

An end-to-end example assembled from the published OpenVerb Inventory, Procurement, Accounting and Python Core packages. A local command-line application discovers low stock, creates a purchase request, records an explicit human review, creates an order, receives goods, updates stock, and posts a balanced journal entry. The application stores execution receipts and events for each business operation.

## Run the complete demonstration

From the repository root, use Python 3.11 or newer.

```sh
python -m pip install -r examples/purchasing/requirements.txt
python examples/purchasing/demo.py
```

The demo creates temporary databases and uses a simulated human review. It orders 10 replacement parts at 250 minor units each and 20 grams of material at 15 minor units each. The first delivery receives four parts and all the material, and the second receives the remaining six parts. The final inventory contains 10 parts and 20 grams. The accounting ledger has two balanced entries for 1,300 and 1,500 minor units, totaling 2,800 minor units ($28.00 in the USD example).

## Use a persistent workspace

Each command opens the same local SQLite workspace. Inspect the request output before running the explicit review command. The CLI is a trusted local host, and the reviewer ID is supplied by its operator; integrations should authenticate the human reviewer themselves.

```sh
python examples/purchasing/purchasing.py --workspace purchasing-data request examples/purchasing/sample-plan.json
python examples/purchasing/purchasing.py --workspace purchasing-data review replenish-001 --reviewer manager --decision approved --reason "Stock and budget reviewed"
python examples/purchasing/purchasing.py --workspace purchasing-data order replenish-001
python examples/purchasing/purchasing.py --workspace purchasing-data receive replenish-001 delivery-1 --date 2026-01-15 --quantities examples/purchasing/first-delivery.json
python examples/purchasing/purchasing.py --workspace purchasing-data receive replenish-001 delivery-2 --date 2026-01-16 --quantities examples/purchasing/final-delivery.json
python examples/purchasing/purchasing.py --workspace purchasing-data status replenish-001
```

The requester cannot review their own request. Procurement rejects orders until their request has been approved. To record a refusal, use `--decision rejected`. The runtime additionally requires exact, single-use host approval for recording the review decision.

Use your own plan JSON with the same fields as `sample-plan.json`. Existing stock is read before the purchase quantity is calculated. The quantity is the difference between target and current stock when current stock is below the reorder threshold. The plan freezes those quantities and prices under its purchase ID. Reusing that ID with different inputs fails. A new ID represents a separate purchasing intent; the reference app leaves open-order planning and netting to the host.

Receive one or more SKUs at a time by providing a JSON object mapping SKU to positive integer quantity. Use the actual delivery date. `--currency` and `--minor-unit` are configurable global options that must match the existing workspace ledger. The reference flow uses positive unit prices in integer minor units, base-unit quantities and one currency per workspace. Inventory assets are debited and goods-received payables credited at the order unit price. Supplier invoicing, taxation, payment and valuation of pre-existing stock are outside the example.

## How the libraries connect

| Library | Responsibility | Shared identifier or data |
|---|---|---|
| Inventory | Stock levels and stock movements | SKU and base unit |
| Procurement | Purchase requests, reviews, orders and goods receipts | Purchase line ID equals SKU; request and order IDs derive from the purchase ID |
| Accounting | Balanced double-entry records | Journal ID derives from the goods receipt; amounts use the order currency and minor unit |
| Python Core | Policy, approval checks, validation and execution receipts | Host actor, tenant, verb ID and execution ID |

The reference application bridges the contracts explicitly. Procurement does not have an inventory SKU field, so this example uses the SKU as its purchase line ID. Inventory quantities are integer base units and Procurement prices are integer currency minor units. Accounting requires a positive balanced posting, so prices must be positive in this example. Before stock movements, the workflow checks order currency, precision, units, ordered quantities and prices against the intended plan. Each delivery's value comes from its recorded quantities and order prices.

## Recover interrupted work

The three domain databases commit independently. The workflow database persists each immutable plan and delivery intent before the related writes, stores progress checkpoints, and records successful and failed execution receipts. A checkpoint may lag a committed operation after an interruption. The stable request, order, delivery, movement and journal IDs allow exact retries to reconcile that gap.

Repeat the identical `request`, `review` or `order` command after interruption. For a delivery recorded in workflow state, run:

```sh
python examples/purchasing/purchasing.py --workspace purchasing-data resume replenish-001 delivery-1
```

The workflow replays the goods receipt, each stock movement, and the journal entry with their original IDs. Existing matching records are returned by the libraries without duplicate writes. If an operation fails, the error and runtime receipt identify the failure. Resolve the underlying issue and resume the unchanged intent. `status` shows the purchase, order, delivery checkpoints, current location stock and workspace-wide trial balance; an unfinished delivery remains visible until accounting is posted. Preserve all four SQLite databases together. The reference app assumes its own stable IDs and order records are controlled by the host and is intended as a starting point for a production workflow with reconciliation.

## Test

```sh
python -m unittest discover -s examples/purchasing -p 'test_*.py' -v
```

The suite uses the installed PyPI packages and fresh on-disk databases. It exercises the actual CLI across processes, human approval and refusal, partial deliveries, conflicts and over-receipt rejection, stable quantities, currency precision, duplicate concurrent deliveries, interruptions after each committed business step (including both deliveries), and recovery from a real stock overflow after the goods receipt has committed. It checks stock movement counts, journal counts, purchase/order/receipt counts, account balances and unique runtime execution receipts.
