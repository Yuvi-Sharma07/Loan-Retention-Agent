"""Save real runs for the static demo: python -m backend.api.record [RUN_ID ...]

Without an id it saves the latest finished run. New runs go first. Older recordings stay,
except one with the same goal, which is replaced.
"""

import json
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from backend.api.main import load_eval_results
from backend.api.runs import load_run

DEMO = Path("frontend/public/demo")


def main():
    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        latest = conn.execute("SELECT run_id FROM audit_logs WHERE event = 'run_finished' ORDER BY log_id DESC LIMIT 1").fetchone()
        runs = [load_run(conn, run_id) for run_id in sys.argv[1:] or latest or []]
    if not runs or any(run is None or run["status"] != "finished" for run in runs):
        sys.exit("Finish a run first, or give the ids of finished runs.")
    for run in runs:
        run["model"] = os.environ["GEMINI_MODEL"]  # so record a run before you change the model in .env
    DEMO.mkdir(parents=True, exist_ok=True)
    file = DEMO / "runs.json"
    older = json.loads(file.read_text(encoding="utf-8"))["runs"] if file.exists() else []
    goals = {run["goal"] for run in runs}
    recording = {"runs": runs + [run for run in older if run["goal"] not in goals]}
    file.write_text(json.dumps(recording, indent=1, default=str), encoding="utf-8")
    (DEMO / "evals.json").write_text(json.dumps(load_eval_results(), indent=1), encoding="utf-8")
    for run in runs:
        print(f"Saved the run: {run['goal']}")


if __name__ == "__main__":
    main()
