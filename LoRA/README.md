# LoRA: a labellable job dataset

Groundwork for training a small model to score jobs against `profile.md`. The
LinkedIn alert emails are not usable as training data: they carry only a title and
a company/location line, with no description. This pulls real postings **with full
descriptions** from the [Arbeitnow](https://www.arbeitnow.com/) public job-board
API instead.

## Fetching

```sh
uv run LoRA/fetch_arbeitnow.py              # 5 pages, 300 jobs each
uv run LoRA/fetch_arbeitnow.py --pages 20
uv run LoRA/fetch_arbeitnow.py --stats      # report what is stored
```

Jobs land in `LoRA/data/jobs_raw.db`, keyed by the Arbeitnow slug, so re-running
adds only new postings. The API returns the newest jobs first and reorders as new
ones arrive, so overlap between pages is normal and is deduplicated.

The fetcher sleeps 1.5 s between pages and sends a plain user-agent, because the
API is free and its terms ask callers not to abuse it. `LoRA/data/` is gitignored:
the postings are not ours to redistribute, and the labels are personal.

## Labelling

The table is shaped like the one in `jobs.db` on purpose, so the tools in the
repository root work on it unchanged, by pointing `DB_PATH` at it:

```sh
DB_PATH=LoRA/data/jobs_raw.db uv run rate_jobs.py    # your own 0-10 label, in my_score
DB_PATH=LoRA/data/jobs_raw.db uv run score_jobs.py   # a local LLM's score, in score
```

Jobs are offered in random order, because the table is in API order, which
clusters by city and company: labelling from the top gives a run of postings from
one city. Use `--in-order` for the old behaviour.

Enter `-1` for a posting that has been taken down. It is stored so the job is not
offered again, and excluded from the agreement statistics in `compare_models.py`,
which counts only labels of 0 or more.

Hand-labelling all of them is not the point; a few hundred teacher labels from a
larger local model, with a hand-checked subset to measure the teacher against, is
the usual shape for this.

## Schema

| Column | Meaning |
| --- | --- |
| `job_id` | Arbeitnow slug, primary key |
| `title`, `company`, `location`, `remote` | Posting metadata |
| `details` | `"Company · Location"`, the same shape `jobs.db` uses |
| `description` | Full posting text, HTML stripped |
| `tags`, `job_types` | JSON lists as returned by the API |
| `url`, `posted_at`, `first_seen` | Provenance |
| `my_score` | Your label, 0-10; `-1` = posting removed |
| `score` | A model's score, for comparison against `my_score` |

## Notes

- Descriptions average ~5 000 characters; `score_jobs.py` runs at `num_ctx: 8192`,
  which fits all but about one posting in 1 500. Raise `num_ctx` if you pull a set
  with longer descriptions.
- `rate_jobs.py` shows only title, company and location. For these postings the
  description is where the signal is, so it is worth printing it while labelling.

Job data from <https://www.arbeitnow.com/>.
