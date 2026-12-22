"""Verify the installed Expenses library with real persistent review records."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_expenses import load_manifest
from openverb_expenses.expenses import ExpenseSession, MAX_MONEY


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "expenses.sqlite"
        session = ExpenseSession(database)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        submission = {"expense_id": "meal", "submitter_id": "alice", "merchant": "Cafe",
                      "description": "Team meeting", "expense_date": "2026-01-05", "currency": "USD",
                      "minor_unit": 2, "amount_minor": 1234, "receipt_reference": "receipt-001"}
        result = execute("expense.submit", **submission)
        assert result["created"] and result["expense"]["status"] == "pending"
        assert not execute("expense.submit", **submission)["created"]
        error("expense.submit", **{**submission, "amount_minor": 1235})
        for changed in ({"amount_minor": True}, {"amount_minor": -1}, {"amount_minor": MAX_MONEY + 1},
                        {"currency": "usd"}, {"minor_unit": 7}, {"minor_unit": False}, {"expense_date": "2026-02-30"}):
            error("expense.submit", **{**submission, "expense_id": "bad", **changed})
        assert execute("expense.summarize")["expense_count"] == 0
        assert execute("expense.summarize", status="pending")["expense_count"] == 1
        assert execute("expense.categorize", expense_id="meal", category="meals")["changed"]
        assert not execute("expense.categorize", expense_id="meal", category="meals")["changed"]
        assert execute("expense.categorize", expense_id="meal", category="meetings")["changed"]
        approved = execute("expense.review", expense_id="meal", reviewer_id="manager",
                           decision="approved", reason="Reviewed")
        assert approved["changed"] and approved["expense"]["status"] == "approved"
        assert not execute("expense.review", expense_id="meal", reviewer_id="manager",
                           decision="approved", reason="Reviewed")["changed"]
        error("expense.review", expense_id="meal", reviewer_id="manager", decision="rejected", reason="Changed")
        error("expense.categorize", expense_id="meal", category="travel")
        assert execute("expense.submit", **submission)["expense"] == approved["expense"]

        for identity, currency, precision, amount, submitter in (
            ("rail", "EUR", 2, 2000, "alice"),
            ("hotel", "USD", 2, 5000, "bob"),
            ("unapproved", "USD", 2, 100, "bob"),
            ("rejected", "USD", 2, 10000, "alice"),
            ("precision", "USD", 3, 1000, "alice"),
        ):
            execute("expense.submit", **{**submission, "expense_id": identity, "currency": currency,
                                        "minor_unit": precision, "amount_minor": amount,
                                        "submitter_id": submitter, "expense_date": "2026-02-05"})
            execute("expense.categorize", expense_id=identity, category="meetings")
            if identity != "unapproved":
                execute("expense.review", expense_id=identity, reviewer_id="manager",
                        decision="rejected" if identity == "rejected" else "approved", reason="Reviewed")
        report = execute("expense.summarize")
        assert report["expense_count"] == 4
        assert report["groups"] == [
            {"currency": "EUR", "minor_unit": 2, "category": "meetings", "amount_minor": 2000, "count": 1},
            {"currency": "USD", "minor_unit": 2, "category": "meetings", "amount_minor": 6234, "count": 2},
            {"currency": "USD", "minor_unit": 3, "category": "meetings", "amount_minor": 1000, "count": 1},
        ]
        assert execute("expense.summarize", submitter_id="alice", through_date="2026-01-31")["expense_count"] == 1
        assert len(execute("expense.list", status="rejected")["expenses"]) == 1
        assert execute("expense.list", limit=2)["truncated"]
        assert execute("expense.list", limit=1, offset=4)["expenses"][0]["expense_id"] == "rejected"
        error("expense.list", from_date="2026-03-01", through_date="2026-01-01")

        def review(decision):
            worker = ExpenseSession(database)
            return worker.execute({"verb": "expense.review", "params": {
                "expense_id": "unapproved", "reviewer_id": "manager", "decision": decision, "reason": "Concurrent",
            }})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(review, ("approved", "rejected")))
        assert sum(result["status"] == "success" for result in results) == 1
        session = ExpenseSession(database)
        assert execute("expense.get", expense_id="meal")["expense"] == approved["expense"]
        assert execute("expense.get", expense_id="unapproved")["expense"]["status"] != "pending"
        error("expense.get", expense_id="unknown")
        print("Expenses installed-package demo passed.")


if __name__ == "__main__":
    main()
