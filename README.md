# Pixel: Onboarding Evidence Assistant

An evidence-checking control panel for employee onboarding and knowledge transfer.

It gathers scattered tracker rows, emails and check-ins and shows the Business Owner each person's progress against an expected readiness date: ahead, on track, behind or can't tell, the projected readiness date, why, and the evidence behind every milestone. Only the technical owner (Technical Lead or Technical Manager) can confirm readiness; target dates change only when you change them, with a reason.

> Other tools give you a confident score. Ours tells you what it knows, how it knows it, and what it doesn't know yet.

Built for the Engineering Albania Student Onboarding Hackathon. All data is fictional; integrations are mocked.

# Quick start

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # optional: add a free Gemini key; without it cached AI answers are used
python scripts/seed.py             # creates data/pixel.db: the 10 real cases + 1000 fictional people
uvicorn app.main:app --reload
```

Open http://localhost:8000 for the UI and http://localhost:8000/docs for the API.

- `python scripts/seed.py --synthetic 0` loads only the 10 real cases; `--synthetic 5000 --seed 7` makes more.
  Synthetic people are fictional, generated without any AI call, and replaced on every run (your decisions on the
  10 real cases are kept). `--reset` starts from an empty database.
- Without the seed step the app still starts: `data/pixel.db` is created on first use with the 10 real cases.
- `.env` must say `DATA_SOURCE=pipeline` (the default). `DATA_SOURCE=mock` serves the frozen `data/mock_api.json`.

# AI answers and offline mode

`data/llm_cache/` holds saved LLM answers, so the app runs without a key or network (`LLM_PROVIDER=mock`).

The first version was seeded by `scripts/seed_llm_cache.py` from hand-checked facts (marked `"_seeded": true`).

Running once with `LLM_PROVIDER=gemini` and a key replaces them with real model output; commit the folder afterwards.

If the live call fails during a demo, the saved answer is used automatically.

# Run the tests

```bash
pytest
```

# Project structure

| Path | What |
| --- | --- |
| `app/main.py` | FastAPI routes; serves the API and the frontend |
| `app/agents/` | Extractor, Validator, Readiness, Reconciler, Forecaster, Planner, Writer, Curator |
| `app/pipeline.py` | Orchestrator: runs the agents for a case, in order |
| `app/db.py` | SQLite store (`data/pixel.db`, standard library `sqlite3`) |
| `app/synthetic.py`, `scripts/seed.py` | Fictional people for scale; the seed command |
| `app/llm.py` | LLM wrapper (Gemini / Groq) with mock mode |
| `config/rules.yaml` | Thresholds, plan lengths, source authority: the executable spec |
| `data/` | Tracker, evidence, `mock_api.json`, LLM cache; `pixel.db` and `uploads/` are created locally (git-ignored) |
| `frontend/` | HTML + plain CSS + Alpine.js (served locally), no build step |
| `tests/` | One test per rule and data trap; runs offline on a throwaway database |
| `docs/AGENT_SPEC.md` | Working specification for the agents |

# Current state

All endpoints run the real agents over the SQLite store (`DATA_SOURCE=pipeline`). The portfolio pages through
`GET /api/cases` (filters, sort, `limit`/`offset`; totals in the `X-Total-Count` and `X-Totals` headers) and answers
in well under a second for 1,000 people. Uploaded message files go to `data/uploads/`; only their text is stored.

# Branches

Work on short-lived branches (`frontend/portfolio`, `backend/validator`, `docs/spec`) and merge into `main`.

The final submission is a pull request reviewed by `federico-memetaj-eng` and our assigned mentor.

# Security

No passwords or credentials are stored. `.env` is git-ignored; never commit API keys.

Project documents are referenced by folder path only, never copied.
