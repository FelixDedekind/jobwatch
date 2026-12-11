"""Fetch LinkedIn job-alert emails from Gmail over IMAP and store new jobs in SQLite.

Setup:
    pip install beautifulsoup4 python-dotenv
    Create a .env file next to this script:
        GMAIL_USER=you@gmail.com
        GMAIL_APP_PASSWORD=abcdefghijklmnop
        GMAIL_LABEL=job-alerts

Usage:
    python fetch_linkedin_alerts.py               # last 7 days
    python fetch_linkedin_alerts.py --days 30
    python fetch_linkedin_alerts.py --dump        # save first email as sample_alert.html
"""

import argparse
import email
import imaplib
import os
import re
import sqlite3
from datetime import date, timedelta
from email.header import decode_header, make_header
from email.message import Message

from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

GMAIL_USER = os.environ["GMAIL_USER"]
GMAIL_APP_PASSWORD = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "")
GMAIL_LABEL = os.getenv("GMAIL_LABEL", "job-alerts")
DB_PATH = os.getenv("DB_PATH", "jobs.db")

# Job links in the alert emails look like
# https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=...
JOB_ID_RE = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)")


def init_db(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute(
        """CREATE TABLE IF NOT EXISTS jobs (
               job_id        TEXT PRIMARY KEY,
               source        TEXT,
               title         TEXT,
               details       TEXT,
               url           TEXT,
               email_subject TEXT,
               email_date    TEXT,
               first_seen    TEXT DEFAULT CURRENT_TIMESTAMP,
               score         INTEGER,
               notified      INTEGER DEFAULT 0
           )"""
    )
    return con


def html_body(msg: Message) -> str:
    """Return the HTML part of an email, or an empty string."""
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            payload = part.get_payload(decode=True) or b""
            return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return ""


def parse_jobs(html: str) -> list[dict]:
    """Collect job IDs and the link texts around them.

    Each job usually has several links (logo, title, company), so all texts
    for one ID are gathered; the first one is normally the job title.
    """
    soup = BeautifulSoup(html, "html.parser")
    texts: dict[str, list[str]] = {}
    for a in soup.find_all("a", href=True):
        m = JOB_ID_RE.search(a["href"])
        if not m:
            continue
        job_id = m.group(1)
        bucket = texts.setdefault(job_id, [])
        text = a.get_text(" ", strip=True)
        if text and text not in bucket:
            bucket.append(text)

    jobs = []
    for job_id, parts in texts.items():
        jobs.append(
            {
                "job_id": job_id,
                "title": parts[0] if parts else "",
                "details": " | ".join(parts[1:]),
                "url": f"https://www.linkedin.com/jobs/view/{job_id}/",
            }
        )
    return jobs


def fetch_alert_emails(days: int):
    """Yield (subject, date, html) for each email under the label in the last `days` days."""
    since = (date.today() - timedelta(days=days)).strftime("%d-%b-%Y")
    with imaplib.IMAP4_SSL("imap.gmail.com", 993) as imap:
        imap.login(GMAIL_USER, GMAIL_APP_PASSWORD)
        status, _ = imap.select(f'"{GMAIL_LABEL}"', readonly=True)  # readonly: don't mark as read
        if status != "OK":
            raise SystemExit(f"Gmail label '{GMAIL_LABEL}' not found")
        _, data = imap.search(None, "SINCE", since)
        for num in data[0].split():
            _, msg_data = imap.fetch(num, "(RFC822)")
            msg = email.message_from_bytes(msg_data[0][1])
            subject = str(make_header(decode_header(msg.get("Subject", ""))))
            yield subject, msg.get("Date", ""), html_body(msg)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7, help="how far back to read emails")
    ap.add_argument("--dump", action="store_true", help="save the first email as sample_alert.html")
    args = ap.parse_args()

    con = init_db(DB_PATH)
    n_emails = n_new = 0
    for subject, sent, html in fetch_alert_emails(args.days):
        n_emails += 1
        if args.dump and n_emails == 1:
            with open("sample_alert.html", "w", encoding="utf-8") as f:
                f.write(html)
        for job in parse_jobs(html):
            cur = con.execute(
                """INSERT OR IGNORE INTO jobs
                   (job_id, source, title, details, url, email_subject, email_date)
                   VALUES (?, 'linkedin', ?, ?, ?, ?, ?)""",
                (job["job_id"], job["title"], job["details"], job["url"], subject, sent),
            )
            if cur.rowcount:
                n_new += 1
                print(f"NEW  {job['title']}  —  {job['details']}\n     {job['url']}")
    con.commit()
    print(f"\n{n_emails} emails read, {n_new} new jobs stored in {DB_PATH}")


if __name__ == "__main__":
    main()