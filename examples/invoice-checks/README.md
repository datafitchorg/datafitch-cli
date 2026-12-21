# Invoice checks

Runs a set of checks on each invoice and lists the problems it finds:

| Check | Flags an invoice when |
|---|---|
| Positive amount | the amount is missing, not a number, or not above 0 |
| Amount limit | the amount is over **Largest normal amount** |
| Known currency | the currency is not one of **Accepted currencies** |
| Dates | a date is missing or unreadable, or it is due before it was issued |

## Settings

| Setting | |
|---|---|
| Largest normal amount | Default 10000. |
| Accepted currencies | ISO codes separated by commas; default `USD,EUR,GBP`. |
| Only invoices with problems | Off: every invoice, with its problems listed. On: only those with at least one. |

## Output

The invoices' columns, plus `issue_count` and `issues` (the problems, separated by `; `).

## How the code is organised

This example shows a plugin split across several files and classes:

```
src/
├── main.py            run(): sets up the checks, runs them, builds the output
├── report.py          IssueReport: collects findings, adds the output columns
└── checks/            a package: one class per check
    ├── __init__.py    checks_for(config): every check, set up from the settings
    ├── base.py        Check: the abstract base class
    ├── amounts.py     PositiveAmount, AmountLimit
    ├── currency.py    KnownCurrency
    └── dates.py       DueAfterIssued
```

- Files under `src/` are imported by their path from `src/`: `import report`,
  `from checks.base import Check`.
- A folder is a package, and modules in it can use relative imports (`from .base import Check`).
- Modules can import each other in any order: they are loaded when first imported.

To add a check, write a `Check` subclass in a module under `checks/`, and add it to
`checks_for()`.
