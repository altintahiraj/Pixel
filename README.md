# Pixel: Onboarding Evidence Assistant

An evidence-checking control panel for employee onboarding and knowledge transfer.
It gathers scattered tracker rows, emails and check-ins and tells the PMO Coordinator the real status of each person,
what is missing or blocked, what proves it, and who should do what next. The Technical Lead confirms readiness.

> Other tools give you a confident score. Ours tells you what it knows, how it knows it, and what it doesn't know yet.

Built for the Engineering Albania Student Onboarding Hackathon. All data is fictional; integrations are mocked.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # optional: add a free Gemini key; without it the app runs in mock mode
uvicorn app.main:app --reload
```

Open http://localhost:8000 for the UI and http://localhost:8000/docs for the API.

## Run the tests

```bash
pytest
```

## Project structure

| Path | What |
| --- | --- |
| `app/main.py` | FastAPI routes; serves the API and the frontend |
| `app/agents/` | Evidence Extractor, Validator, Status Reconciler, Next-Action Agent |
| `app/pipeline.py` | Runs the four agents for one case |
| `app/llm.py` | LLM wrapper (Gemini / Groq) with mock mode |
| `config/rules.yaml` | Thresholds, source authority and status mapping: the executable spec |
| `data/` | Tracker, evidence, requirements, `mock_api.json`, LLM cache |
| `frontend/` | HTML + Tailwind + Alpine.js, no build step |
| `tests/test_traps.py` | One test per data trap |
| `docs/AGENT_SPEC.md` | Working specification for the agents |

## Current state

The API currently serves the responses in `data/mock_api.json` (`DATA_SOURCE=mock`).
When the agents are implemented, set `DATA_SOURCE=pipeline` in `.env` and the same endpoints return live results.

## Branches

Work on short-lived branches (`frontend/portfolio`, `backend/validator`, `docs/spec`) and merge into `main`.
The final submission is a pull request reviewed by `federico-memetaj-eng` and our assigned mentor.

## Security

No passwords or credentials are stored. `.env` is git-ignored; never commit API keys.
Project documents are referenced by folder path only, never copied.
