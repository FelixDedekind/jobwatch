"""Rate jobs yourself, 0-10, to compare the local models against your own judgement.

The model's score is hidden by default so your rating is not anchored by it.

Scores are 0-10. Use -1 for a posting that has been taken down: it is remembered
so the job is not offered again, and left out of the model comparison.

Usage:
    uv run rate_jobs.py              # rate unrated jobs, in random order
    uv run rate_jobs.py --redo       # go through all jobs again
    uv run rate_jobs.py --show-model # reveal the model's score while rating (anchors you)
    uv run rate_jobs.py --in-order   # oldest first instead of random

Your ratings go in the my_score column of jobs.db, which is gitignored.
"""

import argparse
import os
import sqlite3

from dotenv import load_dotenv

load_dotenv()

DB_PATH = os.getenv("DB_PATH", "jobs.db")

HELP = "0-10 = your score, -1 = posting removed, [s]kip, [q]uit and save"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--redo", action="store_true", help="re-rate jobs you already rated")
    ap.add_argument("--show-model", action="store_true", help="show the model's score too")
    ap.add_argument("--in-order", action="store_true",
                    help="oldest first instead of the default random order")
    args = ap.parse_args()

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    if "my_score" not in {r[1] for r in con.execute("PRAGMA table_info(jobs)")}:
        con.execute("ALTER TABLE jobs ADD COLUMN my_score INTEGER")
        con.commit()

    where = "" if args.redo else "WHERE my_score IS NULL"
    # Random by default: the table is in API order, which clusters by city and
    # company, and a labelled set should be a random sample of the data.
    order = "first_seen" if args.in_order else "RANDOM()"
    jobs = con.execute(f"SELECT * FROM jobs {where} ORDER BY {order}").fetchall()
    if not jobs:
        print("Nothing left to rate. Use --redo to go through them again.")
        return

    print(f"{len(jobs)} job(s) to rate.  {HELP}\n")
    rated = 0
    for i, job in enumerate(jobs, 1):
        print(f"--- {i}/{len(jobs)} " + "-" * 50)
        print(f"  {job['title']}")
        print(f"  {job['details']}")
        print(f"  {job['url']}")
        if args.show_model:
            print(f"  model: {job['score']}/10 {job['verdict']} - {job['why']}")
        while True:
            answer = input("  your score > ").strip().lower()
            if answer in ("q", "quit"):
                print(f"\nStopped. {rated} rating(s) saved.")
                return
            if answer in ("s", "skip", ""):
                print()
                break
            try:
                value = int(answer)
            except ValueError:
                print(f"  {HELP}")
                continue
            # -1 marks a posting that no longer exists; it is stored so the job is
            # not offered again, and excluded from the model comparison.
            if -1 <= value <= 10:
                con.execute(
                    "UPDATE jobs SET my_score = ? WHERE job_id = ?", (value, job["job_id"])
                )
                con.commit()
                rated += 1
                print("  marked as removed\n" if value == -1 else "")
                break
            print(f"  {HELP}")
    print(f"Done. {rated} rating(s) saved to {DB_PATH}.")


if __name__ == "__main__":
    main()
