# Loan Retention Agent

An AI agent for a lender. You give it a business goal ("reduce loan customer churn within a fixed budget"). It investigates the data and proposes retention offers. A human approves or rejects each one.

> **All data in this project is synthetic.** A Python script creates it from a fixed random seed. No row describes a real person, loan or bank. Emails use `example.com`, and phone numbers start with 5, which real Indian mobile numbers never do.

**Status:** Phase 1 of 5 (data) is built. The MCP server, agent, evals and UI come next.

## Setup

You need Python 3.11+, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env                 # then set your own password in both lines
docker compose up -d --wait          # start PostgreSQL
uv run python -m backend.data.load   # generate, clean and load the data (resets the database)
uv run pytest                        # run the tests in a separate test database
```

## Data

| Table | What it holds |
|---|---|
| `customers` | One row per person |
| `loans` | Active, completed and refinanced loans |
| `repayments` | Monthly instalments for the last 12 months |
| `support_tickets` | Complaints, queries and requests |
| `offers` | The offers the lender can make |
| `actions` | Offers proposed to customers, and their status |
| `audit_logs` | What happened, when, and who did it |

**Churn** means the customer closed their loan early to move to another lender (`loans.status = 'refinanced'`). A loan repaid to its normal end is not churn.

**Dates.** "Today" in the data is 30 September 2026. Churn happens between 1 July and 30 September 2026, and depends only on what happened up to 30 June 2026. This lets a model be tested without seeing the future.

**Known churn patterns.** The generator uses six patterns, with their weights in `CHURN_WEIGHTS` in `backend/data/generate.py`. Customers churn more often when they pay above the market rate, pay late, complain, ask about closing the loan, or have a high credit score. They churn less often when the loan is two or more years old. The true drivers and probabilities are saved in `data/ground_truth/`. They are never loaded into the database, so the agent cannot read the answers.

**Cleaning.** The raw data has duplicates, missing values and mixed formats. `backend/data/clean.py` fixes a value only when its meaning is certain, and never guesses a missing one. Every item goes to `data/reports/cleaning_changes.csv` with its old and new value.

## Limitations

- The churn patterns are invented, so results here say nothing about real borrowers.
- The same author wrote the mess and the cleaner. The cleaner handles every issue the generator adds, but real data would have problems nobody planned for.
- Two records are merged only when both phone and date of birth match. A person who changed their phone number would be missed.
