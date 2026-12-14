# Candidate profile

Copy this file to `profile.md` and describe yourself. `profile.md` is gitignored,
because it is personal. The whole file is pasted into the model's system prompt,
so write it for a reader who knows nothing about you. Keep it under a page or two.

Jobs scored against an older version of this file are re-scored with
`uv run score_jobs.py --rescore` (the file's hash is stored with each score).

## Hard constraints (a job that breaks one of these scores 0-2)
- Location: which cities, or remote within which region.
- Contract type you will accept (e.g. full-time permanent; no internships).
- Degree requirements you cannot meet (e.g. must not require a PhD).
- Maximum years of experience a posting may demand.

## What I want
- The topics, methods and kinds of team you are aiming for.
- Be specific: concrete methods and tools beat adjectives here.

## What I want to avoid
- Role types to score down even when the topic looks right.

## Background
- Degrees, year, institution, thesis topic.
- Current and previous roles, and what you actually did in them.
- Tools, languages and infrastructure you have really used.
- Languages you speak.

## Honest seniority
- One or two sentences. Being blunt here keeps the model from
  recommending roles you would not get an interview for.
