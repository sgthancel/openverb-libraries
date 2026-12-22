# OpenVerb Expenses

Collect expense submissions, assign categories, record review decisions, and report expenses using a host-selected SQLite database.

```sh
pip install openverb-expenses
```

```python
from openverb_expenses.expenses import ExpenseSession

session = ExpenseSession("expenses.sqlite")

def execute(verb, **params):
    return session.execute({"verb": verb, "params": params})

execute("expense.submit", expense_id="expense-001", submitter_id="employee",
        merchant="Cafe", description="Team meeting", expense_date="2026-02-01",
        currency="USD", minor_unit=2, amount_minor=1234, receipt_reference="receipt-001")
execute("expense.categorize", expense_id="expense-001", category="meals")
execute("expense.review", expense_id="expense-001", reviewer_id="manager",
        decision="approved", reason="Reviewed receipt")
print(execute("expense.summarize"))
```

| Verb | Behavior |
| --- | --- |
| `expense.submit` | Store a pending expense with a stable ID. |
| `expense.categorize` | Assign or update the category of a pending expense. |
| `expense.review` | Record an approved or rejected decision with reviewer and reason. |
| `expense.get` | Retrieve the expense and review metadata. |
| `expense.list` | List expenses with filters and pagination. |
| `expense.summarize` | Report grouped amounts and counts. |

Amounts are positive integers in minor units up to 9,007,199,254,740,991. The host supplies the currency code and precision. Reports group by currency code, precision and category so different currencies are never added together. Totals use exact Python integers and may exceed JavaScript safe integer range. The summary defaults to approved expenses. Pass a different status to report pending or rejected expenses. Listing defaults to all statuses. Both actions support inclusive date filters and a submitter filter.

Expense submission fields are immutable. A repeated identical expense ID returns the existing record even after review. Conflicting reuse is rejected. Pending expenses may be categorized before the final decision. Review changes are transactional and competing decisions cannot overwrite each other.

Receipt references are host-supplied identifiers. The host manages actual receipt files, authenticated submitter and reviewer identities, allowed categories, authorization, any expense rules, and reimbursement decisions. The package maintains expense records and reports.

Requires Python 3.11 or newer and the published OpenVerb Python package. The demo checks persistent submissions, mixed-currency summaries, invalid amounts, duplicate IDs, review decisions, and concurrent reviews.
