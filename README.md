# Loan Retention Agent

An AI agent for a lender. You give it a business goal ("reduce loan customer churn within a fixed budget"). It investigates the data and proposes retention offers. A human approves or rejects each one.

> **All data in this project is synthetic.** A Python script creates it from a fixed random seed. No row describes a real person, loan or bank. Emails use `example.com`, and phone numbers start with 5, which real Indian mobile numbers never do.

**Status:** Phases 1 and 2 of 5 (data and MCP server) are built. The agent, evals and UI come next.

## Setup

You need Python 3.11+, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env                 # then set your own passwords
docker compose up -d --wait          # start PostgreSQL
uv run python -m backend.data.load   # generate, clean and load the data (resets the database)
uv run python -m backend.mcp_server.churn_model   # train the churn model and print its results
uv run python -m backend.mcp_server.server        # start the MCP server on http://127.0.0.1:8001/mcp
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

## MCP server

The agent can reach customer data only through these six tools in `backend/mcp_server/server.py`:

| Tool | What it does |
|---|---|
| `get_schema` | Lists tables and columns with notes |
| `get_metric_definition` | Gives the official definition of a metric, with example SQL |
| `run_sql` | Runs one read-only SELECT, at most 100 rows and 3 seconds |
| `get_customer_profile` | Shows one customer's loans, late payments, tickets and offers |
| `score_churn_risk` | Estimates churn risk and gives the main reasons |
| `propose_offer` | Saves a pending action for a human to approve |

**Limited database logins.** The server never uses the admin login. `agent_readonly` can only SELECT. `agent_proposer` can add a pending action but cannot change one, so the agent cannot approve its own offers.

**SQL safety.** A query must pass a parser check, then runs in a read-only transaction with a time and row limit, using the SELECT-only login. If one layer has a bug, the others still protect the data.

**Churn model.** Logistic regression with six facts per customer. It learns from facts known on 30 June 2026 and who churned after that. Results on 2,000 held out customers:

| Measure | Result |
|---|---|
| AUC (0.5 is guessing, 1.0 is perfect) | 0.6819 |
| AUC of the true probabilities, the realistic ceiling | 0.6985 |
| Churn rate, all held out customers | 10.8% |
| Churn rate, riskiest 10% by the model | 25.5% |

The ceiling is below 1.0 because the generator decides churn with a random draw, so even perfect knowledge of the patterns cannot predict every customer.

## Limitations

- The churn patterns are invented, so results here say nothing about real borrowers.
- The same author wrote the mess and the cleaner. The cleaner handles every issue the generator adds, but real data would have problems nobody planned for.
- Two records are merged only when both phone and date of birth match. A person who changed their phone number would be missed.
- The churn model is tested on different customers, but from the same three months. It has not been tested on a later period.
- The offer cost uses the original loan amount, so it is a little higher than the real cost.
