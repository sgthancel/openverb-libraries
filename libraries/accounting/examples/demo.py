"""Verify the installed Accounting library with a durable double-entry ledger."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_accounting import load_manifest
from openverb_accounting.accounting import AccountingSession, MAX_MONEY


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "ledger.sqlite"
        session = AccountingSession(database, currency="USD", minor_unit=2)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        accounts = [
            ("cash", "Cash", "asset"), ("revenue", "Service revenue", "revenue"),
            ("expenses", "Operating expenses", "expense"), ("equity", "Owner equity", "equity"),
        ]
        for account_id, name, account_type in accounts:
            assert execute("account.register", account_id=account_id, name=name, account_type=account_type)["created"]
        assert not execute("account.register", account_id="cash", name="Cash", account_type="asset")["created"]
        error("account.register", account_id="cash", name="Cash", account_type="expense")
        assert execute("account.list", limit=2)["truncated"]
        assert len(execute("account.list", limit=2, offset=2)["accounts"]) == 2

        def post(entry_id, entry_date, memo, lines):
            return execute("journal.post", entry_id=entry_id, entry_date=entry_date, memo=memo, lines=lines)

        sale = [{"account_id": "cash", "debit_minor": 10000}, {"account_id": "revenue", "credit_minor": 10000}]
        record = post("sale", "2026-01-01", "Service", sale)
        assert record["created"] and record["entry"]["total_minor"] == 10000
        assert not post("sale", "2026-01-01", "Service", sale)["created"]
        error("journal.post", entry_id="sale", entry_date="2026-01-01", memo="Changed", lines=sale)
        expense = [{"account_id": "expenses", "debit_minor": 3000}, {"account_id": "cash", "credit_minor": 3000}]
        post("expense", "2026-02-01", "Supplies", expense)
        assert execute("account.balance", account_id="cash")["balance_minor"] == 7000
        assert execute("account.balance", account_id="cash", through_date="2026-01-31")["balance_minor"] == 10000
        trial = execute("ledger.trial_balance")
        assert trial["balanced"] and trial["debit_minor"] == trial["credit_minor"] == 10000
        assert execute("account.balance", account_id="revenue")["balance_minor"] == -10000
        for invalid in [
            [{"account_id": "cash", "debit_minor": 10}, {"account_id": "revenue", "credit_minor": 11}],
            [{"account_id": "cash", "debit_minor": True}, {"account_id": "revenue", "credit_minor": 1}],
            [{"account_id": "cash", "debit_minor": 1, "credit_minor": 1}, {"account_id": "revenue", "credit_minor": 1}],
            [{"account_id": "cash", "debit_minor": 1}, {"account_id": "unknown", "credit_minor": 1}],
            [{"account_id": "cash", "debit_minor": MAX_MONEY}, {"account_id": "cash", "debit_minor": 1},
             {"account_id": "revenue", "credit_minor": MAX_MONEY}, {"account_id": "revenue", "credit_minor": 1}],
        ]:
            error("journal.post", entry_id="bad", entry_date="2026-02-01", memo="Invalid", lines=invalid)
        assert len(execute("journal.list")["entries"]) == 2

        error("journal.reverse", entry_id="reverse", original_entry_id="expense", entry_date="2026-01-01", memo="Correction")
        reversal = {"entry_id": "reverse", "original_entry_id": "expense", "entry_date": "2026-02-02", "memo": "Correction"}
        assert execute("journal.reverse", **reversal)["created"]
        assert not execute("journal.reverse", **reversal)["created"]
        error("journal.reverse", **{**reversal, "entry_id": "another"})
        assert execute("account.balance", account_id="cash")["balance_minor"] == 10000
        assert execute("account.balance", account_id="expenses")["balance_minor"] == 0
        assert len(execute("journal.list", through_date="2026-01-31")["entries"]) == 1
        assert execute("journal.list", limit=2)["truncated"]

        def concurrent(index):
            worker = AccountingSession(database, currency="USD", minor_unit=2)
            return worker.execute({"verb": "journal.post", "params": {
                "entry_id": "concurrent", "entry_date": "2026-02-03", "memo": "Shared",
                "lines": [{"account_id": "cash", "debit_minor": 50},
                          {"account_id": "equity", "credit_minor": 50}],
            }})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(concurrent, range(2)))
        assert all(result["status"] == "success" for result in results)
        assert sum(result["data"]["created"] for result in results) == 1
        session = AccountingSession(database, currency="USD", minor_unit=2)
        assert execute("journal.get", entry_id="sale")["entry"] == record["entry"]
        assert execute("account.balance", account_id="cash")["balance_minor"] == 10050
        assert execute("ledger.trial_balance")["balanced"]
        try:
            AccountingSession(database, currency="EUR", minor_unit=2)
        except ValueError:
            pass
        else:
            raise AssertionError("Ledger currency changed.")

        # Aggregate turnover can exceed SQLite's signed integer range.
        large = [{"account_id": "cash", "debit_minor": MAX_MONEY}, {"account_id": "equity", "credit_minor": MAX_MONEY}]
        for index in range(1025):
            post(f"large-{index}", "2026-03-01", "Large entry", large)
        assert execute("account.balance", account_id="cash")["balance_minor"] == 1025 * MAX_MONEY + 10050
        assert execute("ledger.trial_balance")["balanced"]
        print("Accounting installed-package demo passed.")


if __name__ == "__main__":
    main()
