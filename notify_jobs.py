"""Send desktop notifications for high-scoring jobs, once each.

Usage:
    uv run notify_jobs.py                  # notify about unnotified jobs scoring >= 7
    uv run notify_jobs.py --min-score 5
    uv run notify_jobs.py --dry-run        # print what would be sent, change nothing
    uv run notify_jobs.py --renotify        # ignore the notified flag (for testing)

Uses notify-send (libnotify), which is present on GNOME/KDE/most desktops.
Settings can also go in .env: DB_PATH, NOTIFY_MIN_SCORE.
"""

import argparse
import html
import os
import shutil
import sqlite3
import subprocess
import sys

from dotenv import load_dotenv

load_dotenv()

DB_PATH = os.getenv("DB_PATH", "jobs.db")
MIN_SCORE = int(os.getenv("NOTIFY_MIN_SCORE", "7"))


def notify(job: sqlite3.Row, dry_run: bool) -> bool:
    """Show one notification. Returns True if it was actually sent."""
    summary = f"{job['score']}/10 · {job['title']}"
    lines = [x for x in (job["details"], job["why"], job["url"]) if x]
    if dry_run:
        indented = "\n          ".join(lines)
        print(f"[dry-run] {summary}\n          {indented}\n")
        return False
    # notify-send renders a small markup subset, so escape &, < and > in the body.
    body = "\n".join(html.escape(x, quote=False) for x in lines)

    # Jobs stay on screen until dismissed so they are not missed while away.
    subprocess.run(
        [
            "notify-send",
            "--app-name=jobwatch",
            "--icon=mail-message-new",
            "--urgency=normal",
            "--expire-time=0",
            summary,
            body,
        ],
        check=True,
    )
    print(f"sent: {summary}")
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-score", type=int, default=MIN_SCORE)
    ap.add_argument("--dry-run", action="store_true", help="print instead of notifying")
    ap.add_argument("--renotify", action="store_true", help="include already-notified jobs")
    args = ap.parse_args()

    if not args.dry_run and not shutil.which("notify-send"):
        sys.exit("notify-send not found. Install libnotify-bin (Debian/Ubuntu: apt install libnotify-bin).")

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    where = "score IS NOT NULL AND score >= ?"
    if not args.renotify:
        where += " AND notified = 0"
    jobs = con.execute(
        f"SELECT * FROM jobs WHERE {where} ORDER BY score DESC, first_seen", (args.min_score,)
    ).fetchall()

    if not jobs:
        print(f"Nothing to notify about (no unnotified jobs scoring >= {args.min_score}).")
        return

    sent = 0
    for job in jobs:
        if notify(job, args.dry_run):
            con.execute("UPDATE jobs SET notified = 1 WHERE job_id = ?", (job["job_id"],))
            con.commit()
            sent += 1
    print(f"\n{len(jobs)} job(s) at or above {args.min_score}/10; {sent} notification(s) sent.")


if __name__ == "__main__":
    main()
