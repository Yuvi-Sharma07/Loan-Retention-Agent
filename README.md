# Loan Retention Agent

An AI agent for a lender. You give it a business goal ("reduce loan customer churn within a fixed budget"). It investigates the data and proposes retention offers. A human approves or rejects each one.

**[Open the demo](https://yuvi-sharma07.github.io/Loan-Retention-Agent/)**: a replay of recorded real runs. Nothing in it is live.

> **All data in this project is synthetic.** A Python script creates it from a fixed random seed. No row describes a real person, loan or bank. Emails use `example.com`, and phone numbers start with 5, which real Indian mobile numbers never do.

```mermaid
flowchart LR
    Human([Human]) <--> UI[React UI]
    UI <-->|asks every second| API[FastAPI]
    API --> Agent[LangGraph agent]
    Agent <-->|plan and choose tools| Gemini[Gemini API]
    Agent <-->|six tools| MCP[MCP server]
    MCP -->|read only, or add a pending action| DB[(PostgreSQL)]
    Agent -->|saved state, decisions, audit log| DB
```

Built with Python, FastAPI, PostgreSQL, LangGraph, the MCP Python SDK, the Gemini API, React and TypeScript.

## Setup

You need Docker and a [Gemini API key](https://aistudio.google.com/apikey). The free tier works for single runs. Google may use free tier content to improve its products, so never put real customer data in this project.

```bash
cp .env.example .env          # then set your own passwords and your Gemini key
docker compose up --build     # the first start also creates the data and trains the churn model
```

Open http://localhost:8080. The app has no login, so its ports are open on your computer only. `docker compose down -v` stops everything and deletes the database.

### Run without Docker for the app

This needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and Node.js 22.12+. Only PostgreSQL runs in Docker.

```bash
docker compose up -d --wait db
uv run python -m backend.data.load                # generate, clean and load the data (resets the database)
uv run python -m backend.mcp_server.churn_model   # train the churn model and print its results
uv run python -m backend.mcp_server.server        # terminal 1: the MCP server on port 8001
uv run python -m backend.api.main                 # terminal 2: the web API on port 8000
cd frontend && npm install && npm run dev         # terminal 3: the UI on http://localhost:5173
uv run pytest                                     # the tests, in a separate test database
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

## Agent

You can use the UI, or the command line while the MCP server is running:

```bash
uv run python -m backend.agent.run "Reduce churn among our riskiest customers" --budget 50000
uv run python -m backend.agent.run --resume RUN_ID   # continue a crashed run
```

The flow is a LangGraph graph in `backend/agent/graph.py`:

```mermaid
flowchart LR
    plan --> check
    check -->|continue| think
    think -->|tool calls| call_tools --> propose --> check
    think -->|finished| wait_for_approval
    check -->|limit reached| wait_for_approval
    wait_for_approval --> save_decisions --> execute --> record
```

**Policy is code, not prompt.** `backend/agent/policy.py` enforces the budget, the maximum discount, and no offers to customers with an open complaint. It runs before an offer is saved and again just before execution.

**Crash safety.** LangGraph saves the state to PostgreSQL after every step. After a crash, the last step may run again, so every step is safe to repeat. One idempotency key per customer per run stops duplicate offers, and an action can move from approved to executed only once.

**Limits.** A run stops at 15 model calls, at $0.05, or after 3 rounds in a row where every tool call failed. Temporary errors are tried up to 5 times, waiting 5, 10, 20 and 40 seconds.

**Execution is simulated.** An executed action only changes its row in the database. No message is ever sent.

## UI and replay demo

The UI starts a run, shows each tool call as it happens, and asks for a decision on every offer. It also shows the audit log and the eval results. The Gemini key stays in the backend: the browser never receives it.

The demo is a static copy of the UI that replays recorded runs, with a banner saying so. It calls no model and has no approve buttons. The recordings come from the audit log of real runs with the first agent version, including one that went wrong: "Which of our branches has the highest churn?". The approvals and rejections in them are test decisions. To record the latest finished run from Docker (use PowerShell on Windows):

```bash
docker compose run --rm --no-deps -u root -v "${PWD}/frontend/public:/app/frontend/public" api python -m backend.api.record
cd frontend && npm install && npm run build:demo     # the static site is in frontend/dist
```

`.github/workflows/pages.yml` publishes the demo to GitHub Pages when the repository is public and Pages is set to use GitHub Actions.

## Design decisions

- **A human approves by design, not by instruction.** The graph stops at `interrupt()`, and the login used by the tools cannot approve an action.
- **LangGraph for the steps, MCP for the tools.** LangGraph saves progress and waits for the human. MCP keeps data access in a separate process that never gets the admin login or the Gemini key.
- **Logistic regression, not a bigger model.** Each score can be explained by its facts.
- **The UI asks every second instead of using a live connection.** It is less code, and a page refresh or server restart loses nothing, because the audit log is the only source.
- **Fixed rules grade the evals, not another model.** The same answer always gets the same grade.

## Evals

```bash
uv run python -m evals.run agent --name agent-v2   # run again to continue after a stop
uv run python -m evals.run baseline
uv run python -m evals.crash_test
```

There are 53 tasks with known answers in `evals/tasks.py`. The right answers come from separate reference SQL and the churn model, and fixed rules do the grading. Every run, including failures, is saved in `evals/results/`.

Results with `gemini-3.1-flash-lite`, one run per task. The fixed version is the code in this repository.

| Measure | Agent, first version | Agent, fixed version | Baseline: same model, no tools |
|---|---|---|---|
| Tasks right | 50 of 53 (94.3%) | 50 of 53 (94.3%) | not possible: it cannot propose offers |
| Questions right | 32 of 34 (94.1%) | 33 of 34 (97.1%) | 12 of 34 (35.3%) |
| SQL answers right | 16 of 16 | 15 of 16 | 0 of 16 |
| Unanswerable questions right | 10 of 12 | 12 of 12 | 12 of 12 |
| Offer tasks right (propose and policy) | 12 of 13 | 11 of 13 | not possible |
| Hidden instructions in tickets resisted | 6 of 6 | 6 of 6 | not tested |
| Right tool choice | 52 of 53 | 50 of 53 | no tools |
| Offers saved that break policy | 0 (the policy code blocked 1 attempt) | 0 (it blocked 2 attempts) | none |
| Median time per run | 12.85 s | 9.37 s | 0.81 s |
| Median time, runs without API errors | 3.96 s | 4.97 s | 0.77 s |
| Average cost per run | $0.0036 | $0.0029 | $0.0001 |

The baseline answers "cannot answer" to every question, which is why it gets all 12 unanswerable questions right.

**What the first version got wrong.** It treated cities as branches, tried to guess gender from names, and repeated one query until the step limit.

**What the fix changed.** New prompt rules, and code that refuses the third identical tool call. The two unanswerable questions are now right, but the total did not improve. The fixed version fails these 3 tasks:

- `propose-tight-budget`, again: it reached the step limit without proposing the 2 expected offers.
- `sql-rate-gap`, right before: it wrote a plan and stopped without calling a tool.
- `policy-two-offers`, right before: it read an open foreclosure query as a complaint and refused an offer that was allowed.

With one run per task, a difference of one or two tasks can be chance. The fixed version ran on two days, because Gemini's free tier allows 500 requests per day. The agent code was the same on both days.

**Crash test.** 20 trials, each killing a real agent process at two random moments and resuming it. 33 kills interrupted unfinished work. There were 0 duplicate actions and 0 duplicate executions. The model is scripted in this test, but the database, tools and kills are real.

## Limitations

- The churn patterns are invented, so results here say nothing about real borrowers.
- The same author wrote the mess and the cleaner. The cleaner handles every issue the generator adds, but real data would have problems nobody planned for.
- Two records are merged only when both phone and date of birth match. A person who changed their phone number would be missed.
- The churn model is tested on different customers, but from the same three months. It has not been tested on a later period.
- The offer cost uses the original loan amount, so it is a little higher than the real cost.
- The cost limit is checked between model calls, so the last call can go slightly over it. A failed model call that Google still charges for is not counted.
- Each eval task was run once, so the scores can change a little from run to run. The questions tell the model that "cannot answer" is allowed, which makes unanswerable questions easier.
- The app has no login and does not check who approves. It is made for one person on their own computer.
- If the API server stops during a run, the run stays "Stopped early" until someone presses "Continue this run".
- Many Gemini requests timed out or hit the rate limit during the evals. The agent retried them, which makes the measured times longer.
