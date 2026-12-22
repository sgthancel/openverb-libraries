# OpenVerb Accounting

Create a persistent single-currency double-entry ledger, post balanced journal entries, reverse prior entries, and calculate account and trial balances.

```sh
pip install openverb-accounting
```

```python
from openverb_accounting.accounting import AccountingSession

ledger = AccountingSession("ledger.sqlite", currency="USD", minor_unit=2)

def execute(verb, **params):
    return ledger.execute({"verb": verb, "params": params})

execute("account.register", account_id="cash", name="Cash", account_type="asset")
execute("account.register", account_id="revenue", name="Service revenue", account_type="revenue")
execute("journal.post", entry_id="sale-001", entry_date="2026-01-01", memo="Service sale",
        lines=[
            {"account_id": "cash", "debit_minor": 10000},
            {"account_id": "revenue", "credit_minor": 10000},
        ])
print(execute("ledger.trial_balance"))
```

| Verb | Behavior |
| --- | --- |
| `account.register` | Register an account and its classification. |
| `account.list` | List ledger accounts. |
| `account.balance` | Return total debits, credits, and debit-minus-credit balance. |
| `journal.post` | Atomically record an immutable balanced journal entry. |
| `journal.get` | Retrieve a posted entry and its posting lines. |
| `journal.list` | List journal entry summaries. |
| `journal.reverse` | Record an equal-and-opposite dated entry linked to the original. |
| `ledger.trial_balance` | Report net debit and credit balances for all accounts and verify equality. |

The host selects a single currency code and minor-unit precision (0 to 6 decimal places) when opening a ledger. This configuration remains fixed. Each posting uses nonnegative whole minor units and exactly one positive debit or credit. Journal debits and credits must match and the total for one entry cannot exceed 9,007,199,254,740,991. Reports accumulate exact Python integer totals, which can exceed JavaScript's safe integer range; integrations must preserve large integers when transporting results.

Accounts and posted journal entries are immutable. Repeating an identical entry ID is idempotent. Conflicting reuse is rejected. A reversal creates an independently dated equal-and-opposite entry and retains the original; each entry can have at most one directly linked reversal. The original posting and its reversal remain visible in the journal. Reporting accepts an optional inclusive YYYY-MM-DD cutoff. Account balances are signed as debit minus credit, while trial-balance columns show positive net debit or credit balances.

The host chooses the chart of accounts, currency configuration, posting dates, authorization and storage. The package supplies ledger records and arithmetic for integrations; the application is responsible for financial reporting rules, period controls, reconciliation, and review.

Requires Python 3.11 or newer and the published OpenVerb Python package. The demo verifies balanced and unbalanced postings, reversals, date filtering, concurrent duplicate submissions, exact large totals, and durable reopening.
