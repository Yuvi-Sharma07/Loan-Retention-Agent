"""Save real runs for the static demo: python -m backend.api.record RUN_ID [RUN_ID ...]"""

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
        runs = [load_run(conn, run_id) for run_id in sys.argv[1:]]
    if not runs or any(run is None or run["status"] != "finished" for run in runs):
        sys.exit("Give one or more ids of finished runs.")
    DEMO.mkdir(parents=True, exist_ok=True)
    recording = {"model": os.environ["GEMINI_MODEL"], "runs": runs}
    (DEMO / "runs.json").write_text(json.dumps(recording, indent=1, default=str), encoding="utf-8")
    (DEMO / "evals.json").write_text(json.dumps(load_eval_results(), indent=1), encoding="utf-8")
    print(f"Saved {len(runs)} runs to {DEMO}")


if __name__ == "__main__":
    main()
