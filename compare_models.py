"""Score the same jobs with several local models and compare them with each other
and with your own ratings from rate_jobs.py.

Usage:
    uv run compare_models.py --run                       # score all jobs with the default models
    uv run compare_models.py --run --models qwen3:14b,mistral-nemo:latest
    uv run compare_models.py --run --limit 5             # quick trial
    uv run compare_models.py                             # just print the report
    uv run compare_models.py --export model_comparison.csv

Results go in the model_scores table of jobs.db. Your own ratings come from the
my_score column (run rate_jobs.py first for the "vs me" columns to mean anything).
"""

import argparse
import csv
import os
import sqlite3
import time

from dotenv import load_dotenv

from score_jobs import profile_and_hash, score_job, verdict_of

load_dotenv()

DB_PATH = os.getenv("DB_PATH", "jobs.db")
PROFILE_PATH = os.getenv("PROFILE_PATH", "profile.md")
DEFAULT_MODELS = ["qwen3:14b", "mistral-nemo:latest", "ministral-3:latest"]


def init_table(con: sqlite3.Connection) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS model_scores (
               job_id       TEXT,
               model        TEXT,
               score        INTEGER,
               verdict      TEXT,
               why          TEXT,
               seconds      REAL,
               profile_hash TEXT,
               scored_at    TEXT,
               PRIMARY KEY (job_id, model)
           )"""
    )
    # rate_jobs.py normally creates this; make sure the report works without it.
    if "my_score" not in {r[1] for r in con.execute("PRAGMA table_info(jobs)")}:
        con.execute("ALTER TABLE jobs ADD COLUMN my_score INTEGER")
    con.commit()


def ranks(xs: list[float]) -> list[float]:
    """Ranks with ties averaged, for Spearman."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    out = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            out[order[k]] = avg
        i = j + 1
    return out


def pearson(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 2:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    da = [x - ma for x in a]
    db = [y - mb for y in b]
    num = sum(x * y for x, y in zip(da, db))
    den = (sum(x * x for x in da) ** 0.5) * (sum(y * y for y in db) ** 0.5)
    return None if den == 0 else num / den


def spearman(a: list[float], b: list[float]) -> float | None:
    return pearson(ranks(a), ranks(b))


def fmt(x: float | None, nd: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def run(con: sqlite3.Connection, models: list[str], limit: int, redo: bool) -> None:
    profile, phash = profile_and_hash(PROFILE_PATH)
    sql = "SELECT * FROM jobs WHERE title IS NOT NULL ORDER BY first_seen"
    if limit:
        sql += f" LIMIT {limit}"
    jobs = [dict(r) for r in con.execute(sql)]
    print(f"{len(jobs)} job(s) x {len(models)} model(s), profile={phash}\n")

    for model in models:
        done = 0
        t0 = time.time()
        for job in jobs:
            if not redo and con.execute(
                "SELECT 1 FROM model_scores WHERE job_id=? AND model=? AND profile_hash=?",
                (job["job_id"], model, phash),
            ).fetchone():
                continue
            try:
                r = score_job(job, profile, model, think=False)
            except Exception as e:
                print(f"  {model} FAILED on {job['title'][:40]}: {e}")
                continue
            con.execute(
                """INSERT OR REPLACE INTO model_scores
                   (job_id, model, score, verdict, why, seconds, profile_hash, scored_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (job["job_id"], model, r["score"], verdict_of(r["score"]), r["why"],
                 r["seconds"], phash, time.strftime("%Y-%m-%d %H:%M:%S")),
            )
            con.commit()
            done += 1
        print(f"  {model:<24} {done} scored in {time.time() - t0:.0f}s")
    print()


def report(con: sqlite3.Connection) -> None:
    models = [r[0] for r in con.execute("SELECT DISTINCT model FROM model_scores ORDER BY model")]
    if not models:
        print("No model scores yet. Run with --run first.")
        return

    # my_score = -1 means the posting was taken down, not a rating of -1, so it
    # must not enter the agreement statistics.
    mine = {r[0]: r[1] for r in con.execute(
        "SELECT job_id, my_score FROM jobs WHERE my_score IS NOT NULL AND my_score >= 0")}
    removed = con.execute(
        "SELECT COUNT(*) FROM jobs WHERE my_score = -1").fetchone()[0]
    scores = {m: {r[0]: r[1] for r in con.execute(
        "SELECT job_id, score FROM model_scores WHERE model=?", (m,))} for m in models}
    secs = {m: [r[0] for r in con.execute(
        "SELECT seconds FROM model_scores WHERE model=?", (m,))] for m in models}

    print(f"Jobs rated by me: {len(mine)}"
          + (f"  (plus {removed} marked as removed, excluded)" if removed else "") + "\n")
    print(f"{'model':<24} {'n':>3} {'mean':>5} {'s/job':>6} | {'vs me: n':>8} {'MAE':>5} "
          f"{'bias':>5} {'rho':>6} {'exact':>6} {'<=1':>5} {'verdict':>7}")
    print("-" * 104)
    for m in models:
        sc = scores[m]
        mean = sum(sc.values()) / len(sc) if sc else 0
        spj = sum(secs[m]) / len(secs[m]) if secs[m] else 0
        common = sorted(set(sc) & set(mine))
        if common:
            a = [float(sc[j]) for j in common]
            b = [float(mine[j]) for j in common]
            mae = sum(abs(x - y) for x, y in zip(a, b)) / len(common)
            bias = sum(x - y for x, y in zip(a, b)) / len(common)
            exact = 100 * sum(x == y for x, y in zip(a, b)) / len(common)
            near = 100 * sum(abs(x - y) <= 1 for x, y in zip(a, b)) / len(common)
            vmatch = 100 * sum(verdict_of(int(x)) == verdict_of(int(y))
                               for x, y in zip(a, b)) / len(common)
            tail = (f"{len(common):>8} {fmt(mae):>5} {bias:>+5.2f} {fmt(spearman(a, b)):>6} "
                    f"{exact:>5.0f}% {near:>4.0f}% {vmatch:>6.0f}%")
        else:
            tail = f"{0:>8} {'-':>5} {'-':>5} {'-':>6} {'-':>6} {'-':>5} {'-':>7}"
        print(f"{m:<24} {len(sc):>3} {mean:>5.2f} {spj:>6.1f} | {tail}")

    if len(models) > 1:
        print("\nAgreement between models (Spearman rho / mean abs. difference):")
        for i, m1 in enumerate(models):
            for m2 in models[i + 1:]:
                common = sorted(set(scores[m1]) & set(scores[m2]))
                if not common:
                    continue
                a = [float(scores[m1][j]) for j in common]
                b = [float(scores[m2][j]) for j in common]
                mad = sum(abs(x - y) for x, y in zip(a, b)) / len(common)
                print(f"  {m1:<24} vs {m2:<24} rho={fmt(spearman(a, b)):>6}  mad={mad:.2f}  n={len(common)}")

    if not mine:
        print("\nNo ratings of your own yet: run `uv run rate_jobs.py` so the "
              '"vs me" columns can be filled in.')


def export(con: sqlite3.Connection, path: str) -> None:
    rows = con.execute(
        """SELECT j.job_id, j.title, j.details, j.my_score, s.model, s.score, s.verdict, s.seconds
           FROM model_scores s JOIN jobs j USING (job_id) ORDER BY j.first_seen, s.model"""
    ).fetchall()
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["job_id", "title", "details", "my_score", "model", "score", "verdict", "seconds"])
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {path}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="score jobs with each model")
    ap.add_argument("--models", default=",".join(DEFAULT_MODELS))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--redo", action="store_true", help="re-score even if already scored")
    ap.add_argument("--export", metavar="CSV", help="write the raw table to a CSV file")
    args = ap.parse_args()

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    init_table(con)
    if args.run:
        run(con, [m.strip() for m in args.models.split(",") if m.strip()], args.limit, args.redo)
    report(con)
    if args.export:
        export(con, args.export)


if __name__ == "__main__":
    main()
