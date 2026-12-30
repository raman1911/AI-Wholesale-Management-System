# Smart Wholesale Manager

A Streamlit app for running a wholesale business: inventory, purchases, sales, money, staff and reports. Data is stored in MySQL and kept separate for each company.

Live demo: https://smart-wholesale-manager.streamlit.app

## Features

| Area | What it does |
| --- | --- |
| Accounts | Company registration, bcrypt passwords, email verification and password reset, session timeout, account lock after repeated wrong passwords, login history |
| Roles | Owner plus employee roles with per-page permissions |
| Inventory | Products (files, batches, serials, prices, barcode), categories, brands, units, packaging, warehouses, transfers, damaged and reserved stock |
| Sales | Multi-item bills, GST per line, payments, returns, refunds, bill editing and cancellation, PDF invoices |
| Purchases | Order slips, approvals, receiving, opening bills, supplier payments and returns |
| Parties | Customer and supplier records, ledgers, statements, balances |
| Finance | Cash and bank books, reconciliation, capital, expenses, GST summaries and HSN/SAC codes |
| Staff | Employee directory, attendance, leave, payroll, salary slips |
| Insights | Dashboard, reports, forecasts, product recommendations, notifications |
| Safety | Per-company backup and restore in the app; full database backup from the command line |

## Setup

Needs Python 3.10 or newer and a MySQL-compatible server.

1. Install the packages: `python -m pip install -r requirements.txt`
2. Create an empty database, for example `CREATE DATABASE wholesale_management;`
3. Copy `.env.example` to `.env` and set `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`. Email features also need the `SMTP_*` values.
4. Create the tables: `python manage.py migrate`
5. Start the app: `streamlit run app.py`

The app never changes the database structure by itself. If an update needs a migration, it says so and stops.

## Database commands

```bash
python manage.py status                          # migration steps still waiting
python manage.py migrate                         # backs up first, then applies them
python manage.py backup                          # whole database, into backups/
python manage.py verify  backups/FILE.jsonl.gz   # check that a backup is complete
python manage.py restore backups/FILE.jsonl.gz EMPTY_DATABASE_NAME
```

A full restore only goes into an empty database, so it cannot overwrite existing data. After restoring, check the data, then point `DB_NAME` at the restored database.

The full backup holds the database only. Files in `attachments/` must be copied separately. The in-app company backup includes that company's attachments.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

Most tests need no database. Tests marked `db` run only when `TEST_DB_NAME` is set to a name containing `test` and different from `DB_NAME`. They create temporary databases named after it and drop them afterwards, so the database user needs permission to create and drop databases. `python -m pytest -m "not db"` skips them.

## Forecasting

`ml_models/forecasting.py` compares four methods on up to six past 28-day windows: random forest, gradient boosting, weekday average and 28-day average. Products with less than 84 days of history use the 28-day average and show no scores.

The accuracy shown is measured on windows that were not used to choose the model: each window is scored with the method that was best on the windows before it. With only one window this is not possible, and `Unseen windows checked` shows 0.

| Score | Meaning |
| --- | --- |
| MAE, RMSE | Typical size of the daily error, in units or rupees |
| WAPE % | Total error as a share of total actual sales |
| Bias | Above 0 means forecasts run high, below 0 low |
| Range coverage % | How often the actual value fell inside the low-high range; the aim is about 80 |
| Better than 28-day average % | Gain over the simplest method; 0 or less means no gain |

Forecasts are estimates. The tests use made-up sales, which checks the code, not how accurate it will be for a real shop.

Product recommendations are rules (counts, thresholds and Apriori), not a trained model. Only the restock rule uses the forecast. Customer repurchase chance uses logistic regression.

## Project structure

```text
app.py               Entry point: login, registration, routing
manage.py            Database commands
authentication/      Login, recovery, registration
dashboard/           Navigation, settings popups and one file per page in pages/
services/            Sales, purchase, refund and backup transactions
database/            Queries, table definitions (setup_db.py), migrations, backup
ml_models/           Forecasting and recommendations
utils/               Rules, reports, PDF and export documents, charts, shared UI
test/                pytest tests
```

## Sharing the code

Do not zip the project folder directly: that includes `.git`, and can include `.env` with your passwords. Commit your work, then run:

```bash
git archive --format=zip -o ../Smart_Wholesale_Manager.zip HEAD
```