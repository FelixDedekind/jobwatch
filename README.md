# jobwatch

Reads LinkedIn job-alert emails from Gmail over IMAP, stores new postings in
SQLite, scores each one against a candidate profile with a **local** LLM through
Ollama, and sends a desktop notification for the ones worth reviewing.

Nothing leaves the machine except the IMAP fetch: the scoring runs on a local
model, so the profile and the postings are never sent to a hosted API.

```
fetch_linkedin_alerts.py  ->  jobs.db  ->  score_jobs.py  ->  notify_jobs.py
                                            (local LLM)        (notify-send)

rate_jobs.py  ->  my own 0-10 ratings  ->  compare_models.py  ->  agreement report
```

| Script | What it does |
| --- | --- |
| `fetch_linkedin_alerts.py` | Reads alert emails under a Gmail label, parses out job id, title and company/location, stores new ones. Deduplicates on the LinkedIn job id. |
| `score_jobs.py` | Scores unscored jobs 0-10 against `profile.md` with a local model, with a short reason and red flags. |
| `notify_jobs.py` | Sends one desktop notification per job at or above a score threshold, once each. |
| `rate_jobs.py` | Lets you score the same jobs yourself, with the model's score hidden, as ground truth. Random order; `-1` marks a removed posting. |
| `compare_models.py` | Scores every job with several local models and reports how they agree with each other and with your own ratings. |

## Setup on a new machine

1. **Install uv** (it fetches its own Python if the machine has none that fits):

   ```sh
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. **Install the dependencies** from the committed lockfile:

   ```sh
   uv sync
   ```

   `requires-python = ">=3.11"`, and `uv.lock` is resolved for that floor, so the
   same lockfile works on x86_64 and on ARM (Raspberry Pi).

3. **Create your `.env`**, then fill it in:

   ```sh
   cp .env.example .env
   ```

   `GMAIL_APP_PASSWORD` must be a Google **app password**, not your account
   password; it needs 2-Step Verification enabled
   (<https://myaccount.google.com/apppasswords>). Spaces are stripped.

4. **Make sure the Gmail label exists.** The label in `GMAIL_LABEL` must already
   exist and have mail in it; the script does not create it and exits with
   `Gmail label '...' not found` if it is missing. In Gmail, create the label,
   then a filter (Settings -> Filters -> Create a new filter) on
   `from:jobalerts-noreply@linkedin.com` with the action "Apply the label".
   Use `GMAIL_LABEL=INBOX` to read straight from the inbox instead.

5. **Write your profile:**

   ```sh
   cp profile.example.md profile.md
   ```

   `profile.md` is gitignored because it is personal. It is pasted verbatim into
   the model's system prompt, so be concrete about hard constraints and honest
   about seniority.

6. **Install Ollama and pull a model** (<https://ollama.com>):

   ```sh
   ollama pull qwen3:14b
   ```

## Running it

```sh
uv run fetch_linkedin_alerts.py --days 30 --dump   # fetch; --dump saves sample_alert.html
uv run score_jobs.py                               # score everything unscored
uv run score_jobs.py --sample                      # try the judge on built-in example jobs
uv run notify_jobs.py --dry-run                    # see what would be notified
uv run notify_jobs.py                              # notify, once per job
```

Useful flags: `score_jobs.py --model <name>`, `--think` (reasoning models, slower),
`--limit N`, and `--rescore` after editing `profile.md` (each score records a hash
of the profile it was made with). Mail is opened read-only, so running the fetch
never marks alert emails as read.

Inspect what is stored:

```sh
sqlite3 jobs.db 'SELECT score, verdict, title, details FROM jobs ORDER BY score DESC;'
```

## Comparing local models against my own judgement

The model's score is only useful if it tracks what I would have said. To check
that, rate the jobs yourself first (the model's score is hidden while you rate,
so it does not anchor you), then run the comparison:

```sh
uv run rate_jobs.py                 # 0-10 per job, -1 if removed, [s]kip, [q]uit
uv run compare_models.py --run      # score every job with each model
uv run compare_models.py            # print the report
uv run compare_models.py --export model_comparison.csv
```

The report gives, per model: mean score, seconds per job, and against your own
ratings the mean absolute error, bias, Spearman rank correlation, exact- and
within-one agreement, and how often the apply/maybe/skip bucket matches. It also
prints agreement between the models themselves, which is worth looking at on its
own: models tend to agree on the *ranking* while disagreeing on the absolute
level, so a threshold tuned for one model does not transfer to another.

Both `rate_jobs.py` and `compare_models.py` write only to `jobs.db`, which is
gitignored, so no personal data or job data enters the repository.

## Scheduling (on the Raspberry Pi)

Not set up in this repo. On the Pi, run the fetch and score steps periodically
with a cron entry, e.g. hourly:

```cron
0 * * * * cd /home/pi/jobwatch && /home/pi/.local/bin/uv run fetch_linkedin_alerts.py >> fetch.log 2>&1
```

or a systemd user timer (`jobwatch.service` + `jobwatch.timer`), which is easier
to inspect with `journalctl`. Use absolute paths either way; cron's `PATH` will
not find `uv`. Note that desktop notifications need a running desktop session, so
on a headless Pi `notify_jobs.py` would need to be replaced with another
transport (e.g. ntfy or Pushover).

## What is not in the repository

`.env` (credentials), `profile.md` (personal), `jobs.db` (job and scoring data),
`sample_alert.html` (a real email, with personalised tracking links), and any
exported CSV. See `.gitignore`.
