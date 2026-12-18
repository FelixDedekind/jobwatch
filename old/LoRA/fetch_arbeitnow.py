"""Pull job postings from the Arbeitnow public API into a labellable SQLite database.

Unlike the LinkedIn alert emails, these postings come with full descriptions, which
is what a scoring model needs to learn from.

Usage:
    uv run LoRA/fetch_arbeitnow.py                   # 5 pages (~1500 jobs)
    uv run LoRA/fetch_arbeitnow.py --pages 20
    uv run LoRA/fetch_arbeitnow.py --db LoRA/data/jobs_raw.db
    uv run LoRA/fetch_arbeitnow.py --stats           # just report what is stored

The table is deliberately shaped like the one in jobs.db, so the existing tools
work on it unchanged:

    DB_PATH=LoRA/data/jobs_raw.db uv run rate_jobs.py      # hand-label 0-10
    DB_PATH=LoRA/data/jobs_raw.db uv run score_jobs.py     # label with a local LLM

Source: https://www.arbeitnow.com/ (free public job-board API). Its terms ask
callers not to abuse it, so this fetcher sleeps between pages and sends a plain
user-agent. The data it downloads is not redistributed: LoRA/data/ is gitignored.
"""

import argparse
import json
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path

from bs4 import BeautifulSoup

API = "https://www.arbeitnow.com/api/job-board-api"
USER_AGENT = "jobwatch/0.1 (personal job-scoring project)"
DEFAULT_DB = "LoRA/data/jobs_raw.db"
SLEEP_SECONDS = 1.5  # be polite: the API is free and asks not to be abused


def init_db(path: str) -> sqlite3.Connection:
    """Same core columns as jobs.db, so rate_jobs.py and score_jobs.py work as-is."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute(
        """CREATE TABLE IF NOT EXISTS jobs (
               job_id      TEXT PRIMARY KEY,   -- the Arbeitnow slug
               source      TEXT,
               title       TEXT,
               details     TEXT,               -- "Company · Location", as in jobs.db
               url         TEXT,
               description TEXT,               -- full posting text, HTML stripped
               company     TEXT,
               location    TEXT,
               remote      INTEGER,
               tags        TEXT,               -- JSON list
               job_types   TEXT,               -- JSON list
               posted_at   TEXT,
               first_seen  TEXT DEFAULT CURRENT_TIMESTAMP,
               my_score    INTEGER,            -- your label 0-10, or -1 = posting removed
               score       INTEGER,            -- a model's score (score_jobs.py)
               notified    INTEGER DEFAULT 0
           )"""
    )
    con.commit()
    return con


def get_page(page: int, timeout: int = 60) -> dict:
    req = urllib.request.Request(f"{API}?page={page}", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} on page {page}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"cannot reach {API} ({e.reason})") from e


def clean(html: str) -> str:
    """Descriptions arrive as HTML; models want plain text."""
    text = BeautifulSoup(html or "", "html.parser").get_text("\n", strip=True)
    return "\n".join(line for line in text.splitlines() if line.strip())


def store(con: sqlite3.Connection, job: dict) -> bool:
    company = job.get("company_name") or ""
    location = job.get("location") or ""
    details = " · ".join(p for p in (company, location) if p)
    posted = job.get("created_at")
    cur = con.execute(
        """INSERT OR IGNORE INTO jobs
           (job_id, source, title, details, url, description, company, location,
            remote, tags, job_types, posted_at)
           VALUES (?, 'arbeitnow', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            job.get("slug"),
            job.get("title") or "",
            details,
            job.get("url") or "",
            clean(job.get("description", "")),
            company,
            location,
            int(bool(job.get("remote"))),
            json.dumps(job.get("tags") or []),
            json.dumps(job.get("job_types") or []),
            time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(posted)) if posted else None,
        ),
    )
    return bool(cur.rowcount)


def stats(con: sqlite3.Connection) -> None:
    n = con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    if not n:
        print("Database is empty.")
        return
    labelled = con.execute("SELECT COUNT(*) FROM jobs WHERE my_score >= 0").fetchone()[0]
    removed = con.execute("SELECT COUNT(*) FROM jobs WHERE my_score = -1").fetchone()[0]
    scored = con.execute("SELECT COUNT(*) FROM jobs WHERE score IS NOT NULL").fetchone()[0]
    remote = con.execute("SELECT COUNT(*) FROM jobs WHERE remote = 1").fetchone()[0]
    chars = con.execute("SELECT AVG(LENGTH(description)) FROM jobs").fetchone()[0] or 0
    print(f"  jobs stored        {n}")
    print(f"  hand-labelled      {labelled}")
    print(f"  marked removed     {removed}")
    print(f"  model-scored       {scored}")
    print(f"  remote             {remote}")
    print(f"  mean description   {chars:.0f} chars")
    print("  top locations:")
    for loc, c in con.execute(
        "SELECT location, COUNT(*) c FROM jobs WHERE location != '' "
        "GROUP BY location ORDER BY c DESC LIMIT 8"
    ):
        print(f"    {c:>5}  {loc}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=5, help="how many pages to pull (300 jobs each)")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--stats", action="store_true", help="only report what is already stored")
    args = ap.parse_args()

    con = init_db(args.db)
    if args.stats:
        stats(con)
        return

    total = new = 0
    for page in range(1, args.pages + 1):
        try:
            payload = get_page(page)
        except RuntimeError as e:
            print(f"page {page}: {e} - stopping")
            break
        jobs = payload.get("data") or []
        if not jobs:
            print(f"page {page}: empty - stopping")
            break
        added = sum(store(con, j) for j in jobs)
        con.commit()
        total += len(jobs)
        new += added
        print(f"  page {page:>3}: {len(jobs):>3} jobs, {added:>3} new")
        if not payload.get("links", {}).get("next"):
            print("  no further pages")
            break
        if page < args.pages:
            time.sleep(SLEEP_SECONDS)

    print(f"\n{total} jobs seen, {new} new, stored in {args.db}\n")
    stats(con)


if __name__ == "__main__":
    main()
