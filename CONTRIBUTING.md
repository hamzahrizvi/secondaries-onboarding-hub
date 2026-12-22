# Contributing

## Set up and test

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest -q
```

The browser tests in `tests/test_ui_tabs.py` need Playwright and Microsoft Edge; they skip without them.

## How work is done here

Each change starts as a work order in `docs/work_order_N.md`: why, the contract (field names and status
codes), the UI, and the tests expected. Work happens on a `dev/wo-N` branch with tests for every item, and
is merged into `main` only after review. Keep it small: standard library first, `Decimal` for money,
parametrised SQL only, no ORM and no front-end build step.

## Data

Never put real fund, LP, administrator or client data in `samples/`, tests, screenshots or issues. Every name
in this repository is invented; please keep it that way.
