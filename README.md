# jobwatch

Reads LinkedIn job-alert emails from Gmail over IMAP and stores new jobs in a
local SQLite database. Jobs are keyed by their LinkedIn job ID, so re-running
the script never stores the same job twice.

Scoring jobs with an LLM and sending push notifications are planned, not built.

## Setup on a new machine

1. **Install uv** (nothing else needs to be installed system-wide; uv fetches
   its own Python if the machine has none that fits):

   ```sh
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. **Install the dependencies** from the committed lockfile:

   ```sh
   uv sync
   ```

   `pyproject.toml` requires Python >= 3.11, and `uv.lock` is resolved for that
   floor, so the same lockfile works on x86_64 and on ARM (Raspberry Pi).

3. **Create your `.env`** from the template and fill in your own values:

   ```sh
   cp .env.example .env
   ```

   | Variable | Meaning |
   | --- | --- |
   | `GMAIL_USER` | Your Gmail address. |
   | `GMAIL_APP_PASSWORD` | A Google **app password**, not your account password. Requires 2-Step Verification to be on; create one at <https://myaccount.google.com/apppasswords>. Spaces are stripped automatically. |
   | `GMAIL_LABEL` | The Gmail label the alert emails are filed under (default `job-alerts`). Must match the label name exactly, including capitalisation. For a nested label use the full path, e.g. `jobs/linkedin`. |
   | `DB_PATH` | Where the SQLite file goes (default `jobs.db`). |

   `.env` is gitignored and must never be committed.

4. **Make sure the Gmail label exists.** The label in `GMAIL_LABEL` must already
   exist in Gmail and have mail in it; the script does not create it and exits
   with `Gmail label '...' not found` if it is missing. In Gmail, create the
   label, then add a filter (Settings -> Filters -> Create a new filter) with
   `from:jobalerts-noreply@linkedin.com` and the action "Apply the label". Use
   `GMAIL_LABEL=INBOX` to read straight from the inbox instead.

## Running it

```sh
uv run fetch_linkedin_alerts.py                 # last 7 days
uv run fetch_linkedin_alerts.py --days 30       # look further back
uv run fetch_linkedin_alerts.py --days 30 --dump  # also save the first email to sample_alert.html
```

`--dump` writes the raw HTML of the first email it reads to `sample_alert.html`.
That is the file to look at when LinkedIn changes its email layout and the
parser starts returning empty or wrong titles.

Mail is opened read-only, so running this never marks your alert emails as read.

Inspect what was stored:

```sh
sqlite3 jobs.db 'SELECT job_id, title, details FROM jobs ORDER BY first_seen DESC LIMIT 20;'
```

## Scheduling (on the Raspberry Pi)

Not set up here, by design — this repo contains no timers. On the Pi, run it
periodically with either a cron entry, e.g. hourly:

```cron
0 * * * * cd /home/pi/jobwatch && /home/pi/.local/bin/uv run fetch_linkedin_alerts.py >> fetch.log 2>&1
```

or a systemd user timer (`jobwatch.service` + `jobwatch.timer`), which is
easier to inspect with `journalctl`. Use absolute paths in either case; cron's
`PATH` will not find `uv`.
