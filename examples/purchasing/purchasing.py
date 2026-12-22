"""Durable purchasing reference workflow using three published OpenVerb libraries."""

import argparse
from contextlib import contextmanager
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from openverb import ApprovalStore, create_runtime
from openverb_accounting import load_manifest as accounting_manifest
from openverb_accounting.accounting import AccountingSession, MAX_MONEY
from openverb_inventory import load_manifest as inventory_manifest
from openverb_inventory.inventory import InventorySession, MAX_QUANTITY
from openverb_procurement import load_manifest as procurement_manifest
from openverb_procurement.procurement import ProcurementSession, MAX_AMOUNT


SERVICE = {"id": "purchasing-workflow", "type": "service"}
CONTEXT = {"tenantId": "purchasing-reference"}
STAGES = ("planned", "requested", "ordered")
DELIVERY_STAGES = ("planned", "received", "stocked", "posted")
STOCK_ACCOUNT = "inventory-asset"
PAYABLE_ACCOUNT = "goods-received-payable"


class WorkflowError(RuntimeError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def stable_id(kind, *parts):
    return f"{kind}-{sha256(canonical(parts).encode('utf-8')).hexdigest()}"


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {label}.")
    return value


def whole(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer between {minimum} and {maximum}.")
    return value


def normalize_spec(spec):
    fields = {"purchase_id", "requester_id", "supplier_id", "supplier_name", "location_id", "location_name", "items"}
    if not isinstance(spec, dict) or set(spec) != fields:
        raise ValueError("Expected purchase, requester, supplier, location and item fields.")
    cleaned = {key: text(spec[key], key) for key in fields - {"items"}}
    items = spec["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 1000:
        raise ValueError("Provide 1 to 1000 inventory items.")
    normalized = {}
    for item in items:
        keys = {"sku", "name", "unit", "reorder_below", "target_quantity", "unit_price_minor"}
        if not isinstance(item, dict) or set(item) != keys:
            raise ValueError("Each item requires a SKU, name, unit, threshold, target and minor-unit price.")
        sku = text(item["sku"], "SKU")
        if sku in normalized:
            raise ValueError("Duplicate SKU in purchasing plan.")
        threshold = whole(item["reorder_below"], "Reorder threshold", 1, MAX_QUANTITY)
        target = whole(item["target_quantity"], "Target quantity", threshold, MAX_QUANTITY)
        price = whole(item["unit_price_minor"], "Unit price", 1, min(MAX_AMOUNT, MAX_MONEY))
        normalized[sku] = {"sku": sku, "name": text(item["name"], "name"), "unit": text(item["unit"], "unit"),
                           "reorder_below": threshold, "target_quantity": target, "unit_price_minor": price}
    return {**cleaned, "items": [normalized[sku] for sku in sorted(normalized)]}


def normalize_delivery(delivery_id, entry_date, quantities):
    text(delivery_id, "delivery ID")
    if not isinstance(entry_date, str) or date.fromisoformat(entry_date).isoformat() != entry_date:
        raise ValueError("Delivery date must be YYYY-MM-DD.")
    if not isinstance(quantities, dict) or not quantities:
        raise ValueError("Supply a nonempty object mapping SKU to received quantity.")
    if any(not isinstance(sku, str) or not sku.strip() for sku in quantities):
        raise ValueError("Delivery SKU keys must be nonempty strings.")
    return {"delivery_id": delivery_id, "date": entry_date, "lines": [
        {"line_id": text(sku, "SKU"), "quantity": whole(quantity, "Received quantity", 1, MAX_QUANTITY)}
        for sku, quantity in sorted(quantities.items())
    ]}


class PurchasingApp:
    """Host orchestration with independent commits, immutable intents and stable IDs."""

    def __init__(self, workspace, *, currency="USD", minor_unit=2, after_step=None):
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.currency, self.minor_unit = currency, minor_unit
        self.after_step = after_step
        self.state = self.workspace / "workflow.sqlite"
        inventory = InventorySession(self.workspace / "inventory.sqlite")
        procurement = ProcurementSession(self.workspace / "procurement.sqlite")
        accounting = AccountingSession(self.workspace / "accounting.sqlite", currency=currency, minor_unit=minor_unit)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS purchases (
                    purchase_id TEXT PRIMARY KEY, spec TEXT NOT NULL, lines TEXT NOT NULL, stage INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS deliveries (
                    purchase_id TEXT NOT NULL, delivery_id TEXT NOT NULL, intent TEXT NOT NULL, stage INTEGER NOT NULL,
                    PRIMARY KEY(purchase_id, delivery_id), FOREIGN KEY(purchase_id) REFERENCES purchases(purchase_id)
                );
                CREATE TABLE IF NOT EXISTS execution_receipts (
                    execution_id TEXT PRIMARY KEY, receipt TEXT NOT NULL, events TEXT NOT NULL
                );
            """)
        self.approvals = ApprovalStore(authorize_reviewer=lambda reviewer, approval, decision: (
            reviewer == approval["request"]["actor"]
            and reviewer["id"] == approval["request"]["args"]["reviewer_id"]
        ))
        self.runtimes = {}
        for manifest, adapter in ((inventory_manifest, inventory), (procurement_manifest, procurement),
                                  (accounting_manifest, accounting)):
            runtime = create_runtime(manifest(), executor=adapter.execute, policy=self._policy,
                                     approvals=self.approvals,
                                     requires_approval=lambda verb, request: verb["id"] == "purchase.review")
            self.runtimes.update({verb["id"]: runtime for verb in runtime.introspect()})

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.state, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _policy(verb, actor, context):
        permitted = context == CONTEXT and (actor["type"] == "user" if verb["id"] == "purchase.review" else actor == SERVICE)
        if permitted:
            return {"decision": "allow", "reasons": ["purchasing_host"]}
        return {"decision": "deny", "reasons": ["host_role_required"], "code": "FORBIDDEN", "message": "Host role required."}

    def _call(self, verb, params, *, actor=SERVICE, approval_id=None, step=None):
        request = {"verbId": verb, "args": params, "actor": actor, "context": CONTEXT}
        response = self.runtimes[verb].execute(request, approval_id=approval_id)
        receipt = response["receipt"]
        with self._connect() as db:
            db.execute("INSERT INTO execution_receipts VALUES (?, ?, ?)",
                       (receipt["executionId"], canonical(receipt), canonical(response["events"])))
        if not response["ok"]:
            reason = response.get("reason", {}).get("message") or response.get("error", "Execution failed.")
            raise WorkflowError(f"{verb}: {reason} (receipt {receipt['executionId']})")
        if step is not None and self.after_step is not None:
            self.after_step(step)
        return response["result"]

    def _purchase(self, purchase_id):
        with self._connect() as db:
            row = db.execute("SELECT * FROM purchases WHERE purchase_id=?", (purchase_id,)).fetchone()
        if row is None:
            raise WorkflowError("Unknown purchase. Create a replenishment request first.")
        return json.loads(row["spec"]), json.loads(row["lines"]), row["stage"]

    @staticmethod
    def _request_id(purchase_id):
        return stable_id("request", purchase_id)

    @staticmethod
    def _order_id(purchase_id):
        return stable_id("order", purchase_id)

    def _purchase_stage(self, purchase_id, stage):
        with self._connect() as db:
            db.execute("UPDATE purchases SET stage=MAX(stage, ?) WHERE purchase_id=?", (stage, purchase_id))

    def _delivery_stage(self, purchase_id, delivery_id, stage):
        with self._connect() as db:
            db.execute("UPDATE deliveries SET stage=MAX(stage, ?) WHERE purchase_id=? AND delivery_id=?",
                       (stage, purchase_id, delivery_id))

    def _setup(self, spec):
        self._call("supplier.register", {"supplier_id": spec["supplier_id"], "name": spec["supplier_name"]})
        self._call("inventory.register_location", {"location_id": spec["location_id"], "name": spec["location_name"]})
        for item in spec["items"]:
            self._call("inventory.register_product", {key: item[key] for key in ("sku", "name", "unit")})
        for account_id, name, kind in ((STOCK_ACCOUNT, "Inventory asset", "asset"),
                                       (PAYABLE_ACCOUNT, "Goods received payable", "liability")):
            self._call("account.register", {"account_id": account_id, "name": name, "account_type": kind})

    def _stock(self, sku, location):
        return self._call("inventory.balance", {"sku": sku, "location_id": location})["balances"][0]["quantity"]

    def request_replenishment(self, spec):
        spec = normalize_spec(spec)
        purchase_id = spec["purchase_id"]
        with self._connect() as db:
            existing = db.execute("SELECT spec FROM purchases WHERE purchase_id=?", (purchase_id,)).fetchone()
        if existing is None:
            self._setup(spec)
            lines = []
            for item in spec["items"]:
                stock = self._stock(item["sku"], spec["location_id"])
                if stock < item["reorder_below"]:
                    lines.append({"line_id": item["sku"], "description": item["name"], "unit": item["unit"],
                                  "quantity": item["target_quantity"] - stock, "unit_price_minor": item["unit_price_minor"]})
            if sum(line["quantity"] * line["unit_price_minor"] for line in lines) > min(MAX_AMOUNT, MAX_MONEY):
                raise ValueError("Purchase total exceeds the supported amount.")
            with self._connect() as db:
                db.execute("INSERT INTO purchases VALUES (?, ?, ?, 0) ON CONFLICT(purchase_id) DO NOTHING",
                           (purchase_id, canonical(spec), canonical(lines)))
        saved, lines, _ = self._purchase(purchase_id)
        if saved != spec:
            raise WorkflowError("Purchase ID already belongs to a different replenishment plan.")
        if not lines:
            return {"purchase_id": purchase_id, "status": "stock_sufficient", "lines": []}
        result = self._call("purchase.request", {"request_id": self._request_id(purchase_id), "requester_id": spec["requester_id"],
                                                "purpose": f"Replenish stock for {purchase_id}", "currency": self.currency,
                                                "minor_unit": self.minor_unit, "lines": lines}, step="purchase.request")
        self._purchase_stage(purchase_id, 1)
        return result

    def review(self, purchase_id, *, reviewer_id, decision, reason):
        spec, lines, stage = self._purchase(purchase_id)
        text(reviewer_id, "reviewer ID")
        text(reason, "review reason")
        if stage < 1 or not lines:
            raise WorkflowError("No submitted purchase request to review.")
        if reviewer_id == spec["requester_id"]:
            raise WorkflowError("The requester cannot approve or reject their own purchase.")
        if decision not in ("approved", "rejected"):
            raise ValueError("Decision must be approved or rejected.")
        actor = {"id": reviewer_id, "type": "user"}
        params = {"request_id": self._request_id(purchase_id), "reviewer_id": reviewer_id, "decision": decision, "reason": reason}
        runtime = self.runtimes["purchase.review"]
        approval = runtime.request_approval({"verbId": "purchase.review", "args": params, "actor": actor, "context": CONTEXT})
        # This method is a trusted host operation, called after the human chooses a decision.
        self.approvals.decide(approval["id"], reviewer=actor, decision="approve", reason=reason)
        return self._call("purchase.review", params, actor=actor, approval_id=approval["id"], step="purchase.review")

    def order(self, purchase_id):
        spec, lines, stage = self._purchase(purchase_id)
        if stage < 1 or not lines:
            raise WorkflowError("No submitted purchase request to order.")
        result = self._call("order.create", {"order_id": self._order_id(purchase_id), "request_id": self._request_id(purchase_id),
                                            "supplier_id": spec["supplier_id"]}, step="order.create")
        self._purchase_stage(purchase_id, 2)
        return result

    def receive(self, purchase_id, delivery_id, entry_date, quantities):
        spec, lines, stage = self._purchase(purchase_id)
        if stage < 2:
            raise WorkflowError("Create an approved purchase order before recording a delivery.")
        intent = normalize_delivery(delivery_id, entry_date, quantities)
        by_sku = {line["line_id"]: line for line in lines}
        if any(line["line_id"] not in by_sku or line["quantity"] > by_sku[line["line_id"]]["quantity"] for line in intent["lines"]):
            raise ValueError("Delivery refers to an unknown SKU or exceeds the ordered quantity.")
        with self._connect() as db:
            previous = db.execute("SELECT intent FROM deliveries WHERE purchase_id=? AND delivery_id=?",
                                  (purchase_id, delivery_id)).fetchone()
        if previous is None:
            order = self._call("order.get", {"order_id": self._order_id(purchase_id)})["order"]
            remaining = {line["line_id"]: line["remaining_quantity"] for line in order["lines"]}
            if order["status"] not in ("ordered", "partial") or any(line["quantity"] > remaining[line["line_id"]] for line in intent["lines"]):
                # A concurrent retry may already have committed this exact intent.
                with self._connect() as db:
                    previous = db.execute("SELECT intent FROM deliveries WHERE purchase_id=? AND delivery_id=?",
                                          (purchase_id, delivery_id)).fetchone()
                if previous is None:
                    raise WorkflowError("Delivery exceeds remaining quantities or the order is closed.")
            with self._connect() as db:
                db.execute("INSERT INTO deliveries VALUES (?, ?, ?, 0) ON CONFLICT(purchase_id, delivery_id) DO NOTHING",
                           (purchase_id, delivery_id, canonical(intent)))
        saved = self._delivery(purchase_id, delivery_id)
        if saved != intent:
            raise WorkflowError("Delivery ID already belongs to a different date or quantities.")
        return self._complete_delivery(purchase_id, spec, by_sku, saved)

    def _delivery(self, purchase_id, delivery_id):
        with self._connect() as db:
            row = db.execute("SELECT intent FROM deliveries WHERE purchase_id=? AND delivery_id=?",
                             (purchase_id, delivery_id)).fetchone()
        if row is None:
            raise WorkflowError("Unknown delivery intent.")
        return json.loads(row["intent"])

    def resume(self, purchase_id, delivery_id):
        spec, lines, _ = self._purchase(purchase_id)
        return self._complete_delivery(purchase_id, spec, {line["line_id"]: line for line in lines},
                                       self._delivery(purchase_id, delivery_id))

    def _complete_delivery(self, purchase_id, spec, by_sku, intent):
        delivery_id = intent["delivery_id"]
        receipt_id = stable_id("delivery", purchase_id, delivery_id)
        order = self._call("order.get", {"order_id": self._order_id(purchase_id)})["order"]
        if (order["currency"], order["minor_unit"]) != (self.currency, self.minor_unit):
            raise WorkflowError("Purchase and accounting currencies or minor units differ.")
        order_lines = {line["line_id"]: line for line in order["lines"]}
        total = 0
        for line in intent["lines"]:
            sku, quantity = line["line_id"], line["quantity"]
            planned, ordered = by_sku[sku], order_lines[sku]
            if any(planned[key] != ordered[key] for key in ("unit", "quantity", "unit_price_minor")):
                raise WorkflowError("Purchase line and order unit, quantity or price differ.")
            total += quantity * ordered["unit_price_minor"]
        received = self._call("order.receive", {"order_id": self._order_id(purchase_id), "receipt_id": receipt_id,
                                                "lines": intent["lines"]}, step="order.receive")
        self._delivery_stage(purchase_id, delivery_id, 1)
        if received["receipt"]["lines"] != intent["lines"]:
            raise WorkflowError("The recorded goods receipt differs from the delivery intent.")
        movements = []
        for line in received["receipt"]["lines"]:
            sku, quantity = line["line_id"], line["quantity"]
            movement = self._call("inventory.move", {"movement_id": stable_id("movement", receipt_id, sku), "sku": sku,
                                                      "quantity": quantity, "destination": spec["location_id"],
                                                      "reason": f"Goods received: {receipt_id}"}, step=f"inventory.move:{sku}")
            movements.append(movement["movement"])
        self._delivery_stage(purchase_id, delivery_id, 2)
        posting = self._call("journal.post", {"entry_id": stable_id("journal", receipt_id), "entry_date": intent["date"],
                                              "memo": f"Goods received: {receipt_id}", "lines": [
                                                  {"account_id": STOCK_ACCOUNT, "debit_minor": total},
                                                  {"account_id": PAYABLE_ACCOUNT, "credit_minor": total},
                                              ]}, step="journal.post")
        self._delivery_stage(purchase_id, delivery_id, 3)
        return {"order": received["order"], "goods_receipt": received["receipt"], "movements": movements, "journal": posting["entry"]}

    def status(self, purchase_id):
        spec, lines, stage = self._purchase(purchase_id)
        with self._connect() as db:
            deliveries = db.execute("SELECT delivery_id, intent, stage FROM deliveries WHERE purchase_id=? ORDER BY delivery_id",
                                    (purchase_id,)).fetchall()
        return {"purchase_id": purchase_id, "stage": STAGES[stage] if lines else "stock_sufficient", "planned_lines": lines,
                "request": self._call("purchase.get", {"request_id": self._request_id(purchase_id)})["request"] if stage >= 1 else None,
                "order": self._call("order.get", {"order_id": self._order_id(purchase_id)})["order"] if stage >= 2 else None,
                "deliveries": [{"intent": json.loads(row["intent"]), "stage": DELIVERY_STAGES[row["stage"]]} for row in deliveries],
                "stock": {item["sku"]: self._stock(item["sku"], spec["location_id"]) for item in spec["items"]},
                "ledger": self._call("ledger.trial_balance", {})}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--currency", default="USD")
    parser.add_argument("--minor-unit", type=int, default=2)
    commands = parser.add_subparsers(dest="command", required=True)
    request = commands.add_parser("request")
    request.add_argument("spec", type=Path)
    for name in ("review", "order", "receive", "resume", "status"):
        command = commands.add_parser(name)
        command.add_argument("purchase_id")
        if name == "review":
            command.add_argument("--reviewer", required=True)
            command.add_argument("--decision", choices=["approved", "rejected"], required=True)
            command.add_argument("--reason", required=True)
        if name in ("receive", "resume"):
            command.add_argument("delivery_id")
        if name == "receive":
            command.add_argument("--date", required=True)
            command.add_argument("--quantities", required=True, type=Path)
    args = parser.parse_args()
    try:
        app = PurchasingApp(args.workspace, currency=args.currency, minor_unit=args.minor_unit)
        if args.command == "request":
            result = app.request_replenishment(read_json(args.spec))
        elif args.command == "review":
            result = app.review(args.purchase_id, reviewer_id=args.reviewer, decision=args.decision, reason=args.reason)
        elif args.command == "receive":
            result = app.receive(args.purchase_id, args.delivery_id, args.date, read_json(args.quantities))
        elif args.command == "resume":
            result = app.resume(args.purchase_id, args.delivery_id)
        else:
            result = getattr(app, args.command)(args.purchase_id)
        print(json.dumps(result, indent=2))
    except (ValueError, WorkflowError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
