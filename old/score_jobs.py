"""Score stored jobs against profile.md with a local LLM via Ollama.

Usage:
    uv run score_jobs.py --sample                 # try the judge on built-in example jobs
    uv run score_jobs.py                          # score all unscored jobs in jobs.db
    uv run score_jobs.py --model qwen3:14b --think
    uv run score_jobs.py --rescore                # also re-score jobs from an older profile.md

Settings can also go in .env: OLLAMA_URL, OLLAMA_MODEL, DB_PATH.
"""

import argparse
import hashlib
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request

from dotenv import load_dotenv

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:14b")
DB_PATH = os.getenv("DB_PATH", "jobs.db")
PROFILE_PATH = os.getenv("PROFILE_PATH", "profile.md")

# The model must answer with exactly this structure (Ollama enforces it).
SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "minimum": 0, "maximum": 10},
        "verdict": {"type": "string", "enum": ["apply", "maybe", "skip"]},
        "why": {"type": "string"},
        "red_flags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["score", "verdict", "why", "red_flags"],
}

SYSTEM_PROMPT = """You are a strict, honest job-fit screener for one candidate.
You get the candidate's profile and one job posting. Judge how well the job fits
the candidate's goals AND how realistic it is that they get an interview.

Scoring rubric:
- 9-10: excellent fit on topic, seniority and location; apply today.
- 7-8: good fit with minor gaps; worth applying.
- 5-6: partial fit; topic or seniority is off but it could work.
- 3-4: weak fit; mostly irrelevant or clearly too senior.
- 0-2: breaks a hard constraint or is unrelated.
Most postings should score below 5. Do not be generous.
If the posting text is short (only title, company and location), judge from what is
there and say in "why" that the description was missing.

verdict: "apply" for 7-10, "maybe" for 5-6, "skip" for 0-4.
why: at most two sentences, concrete.
red_flags: short items such as "requires PhD", "5+ years", "wrong city"; empty if none.

CANDIDATE PROFILE:
{profile}"""

# Invented example postings for --sample (not real job ads).
SAMPLE_JOBS = [
    {
        "job_id": "sample-1",
        "title": "Machine Learning Scientist, Physics Surrogates",
        "details": "Example AI GmbH · Linz, Austria (hybrid)",
        "description": "Train neural-operator and transformer surrogates on CFD and "
        "structural-mechanics data. Build simulation data pipelines on our GPU cluster. "
        "Master's or PhD in physics, engineering or CS. PyTorch required; experience "
        "with OpenFOAM or similar solvers is a plus. 0-3 years of experience.",
    },
    {
        "job_id": "sample-2",
        "title": "Senior Staff Research Scientist, Generative Models",
        "details": "Big Lab · London, UK",
        "description": "Lead research on diffusion models for images. PhD required, "
        "8+ years of research experience and a strong first-author record at NeurIPS/ICML.",
    },
    {
        "job_id": "sample-3",
        "title": "Data Analyst, Marketing",
        "details": "Retail Co · Vienna, Austria",
        "description": "Build dashboards in Power BI and analyse campaign performance.",
    },
    {
        "job_id": "sample-4",
        "title": "Computational Materials Scientist (MLIPs)",
        "details": "Materials Startup · Munich, Germany",
        "description": "Develop and fine-tune machine-learned interatomic potentials "
        "(MACE, NequIP) and run large MD campaigns for polymer and alloy design. "
        "MSc or PhD in physics/chemistry. LAMMPS and HPC experience expected.",
    },
    {
        "job_id": "sample-5",
        "title": "Machine Learning Engineer",
        "details": "Some Company · Graz, Austria",
        "description": "",
    },
]


def verdict_of(score: int) -> str:
    """The rubric's buckets. Applied in code so score and verdict cannot disagree."""
    return "apply" if score >= 7 else "maybe" if score >= 5 else "skip"


def profile_and_hash(path: str) -> tuple[str, str]:
    text = open(path, encoding="utf-8").read()
    return text, hashlib.sha256(text.encode()).hexdigest()[:12]


def _post(path: str, payload: dict, timeout: int = 600) -> dict:
    req = urllib.request.Request(
        OLLAMA_URL + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Ollama HTTP {e.code}: {e.read().decode(errors='replace')}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Can't reach Ollama at {OLLAMA_URL} ({e.reason}). Is it running?") from e


def score_job(job: dict, profile: str, model: str, think: bool) -> dict:
    """Score one job. This is the only function that talks to an LLM,
    so swapping Ollama for claude -p or the API later only changes this."""
    posting = (
        f"Title: {job.get('title', '')}\n"
        f"Company / location: {job.get('details', '')}\n"
        f"Description: {job.get('description') or '(not available)'}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT.replace("{profile}", profile)},
            {"role": "user", "content": "JOB POSTING:\n" + posting},
        ],
        "format": SCHEMA,
        "stream": False,
        "think": think,
        "options": {"temperature": 0, "num_ctx": 8192},
    }
    try:
        resp = _post("/api/chat", payload)
    except RuntimeError as e:
        # Models without a thinking mode reject the "think" field; retry without it.
        if "think" not in str(e).lower():
            raise
        payload.pop("think")
        resp = _post("/api/chat", payload)
    result = json.loads(resp["message"]["content"])
    # Models sometimes return a verdict that contradicts their own score
    # (e.g. 4/10 "maybe"), so derive it from the score instead of trusting it.
    result["verdict"] = verdict_of(result["score"])
    result["seconds"] = round(resp.get("total_duration", 0) / 1e9, 1)
    return result


def init_columns(con: sqlite3.Connection) -> None:
    """Add scoring columns to the jobs table created by fetch_linkedin_alerts.py."""
    have = {row[1] for row in con.execute("PRAGMA table_info(jobs)")}
    for col, typ in [
        ("description", "TEXT"),
        ("verdict", "TEXT"),
        ("why", "TEXT"),
        ("red_flags", "TEXT"),
        ("profile_hash", "TEXT"),
        ("model", "TEXT"),
        ("scored_at", "TEXT"),
    ]:
        if col not in have:
            con.execute(f"ALTER TABLE jobs ADD COLUMN {col} {typ}")
    con.commit()


def print_result(job: dict, r: dict) -> None:
    flags = f"  ⚑ {', '.join(r['red_flags'])}" if r["red_flags"] else ""
    print(f"[{r['score']:>2}/10 {r['verdict']:<5}] {job['title']} — {job.get('details', '')}")
    print(f"           {r['why']}{flags}  ({r['seconds']}s)\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--think", action="store_true", help="let Qwen reason before answering (slower)")
    ap.add_argument("--sample", action="store_true", help="score built-in example jobs, no database")
    ap.add_argument("--rescore", action="store_true", help="re-score jobs scored with an older profile")
    ap.add_argument("--limit", type=int, default=0, help="score at most N jobs")
    args = ap.parse_args()

    profile, phash = profile_and_hash(PROFILE_PATH)
    print(f"model={args.model}  think={args.think}  profile={phash}\n")

    if args.sample:
        for job in SAMPLE_JOBS:
            print_result(job, score_job(job, profile, args.model, args.think))
        return

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    init_columns(con)
    where = "score IS NULL" + (" OR profile_hash IS NOT ?" if args.rescore else "")
    params = (phash,) if args.rescore else ()
    sql = f"SELECT * FROM jobs WHERE {where} ORDER BY first_seen"
    if args.limit:
        sql += f" LIMIT {args.limit}"
    jobs = [dict(r) for r in con.execute(sql, params)]
    if not jobs:
        print("Nothing to score.")
        return

    for job in jobs:
        try:
            r = score_job(job, profile, args.model, args.think)
        except Exception as e:  # keep going; the job stays unscored for the next run
            print(f"FAILED {job['title']}: {e}\n")
            continue
        con.execute(
            """UPDATE jobs SET score=?, verdict=?, why=?, red_flags=?, profile_hash=?,
               model=?, scored_at=? WHERE job_id=?""",
            (r["score"], r["verdict"], r["why"], json.dumps(r["red_flags"]), phash,
             args.model, time.strftime("%Y-%m-%d %H:%M:%S"), job["job_id"]),
        )
        con.commit()
        print_result(job, r)


if __name__ == "__main__":
    main()
