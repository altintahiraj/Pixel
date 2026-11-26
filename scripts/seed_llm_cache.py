"""Pre-fills data/llm_cache with hand-checked extractor answers taken from data/mock_api.json.

Why: lets the full pipeline run offline (LLM_PROVIDER=mock) before anyone has an API key.
Seeded entries are marked "_seeded": true. A live run (LLM_PROVIDER=gemini) overwrites them
with real model output, which is then committed for the demo.
Run: python scripts/seed_llm_cache.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import data, llm  # noqa: E402
from app.agents.extractor import build_prompt  # noqa: E402

mock = json.loads((data.DATA / "mock_api.json").read_text())
facts_by_source = {}
for case in mock["GET /api/cases/{id}"].values():
    for f in case["facts"]:
        facts_by_source.setdefault(f["source_id"], []).append(f)

items = list(data.evidence_all())
demo = mock["POST /api/cases/{id}/evidence/preview"]["ONB-002"]
demo_ev = data.new_evidence("ONB-002", demo["request"]["text"], demo["request"]["from_role"], demo["request"]["date"])
items.append(demo_ev)
facts_by_source[demo_ev["evidence_id"]] = demo["response"]["facts"]

llm.CACHE.mkdir(exist_ok=True)
for ev in items:
    answer = {"_seeded": True, "facts": [{k: f[k] for k in ("type", "subject", "value", "quote")}
                                         for f in facts_by_source.get(ev["evidence_id"], [])]}
    (llm.CACHE / f"{llm._key(build_prompt(ev))}.json").write_text(json.dumps(answer, indent=2))
    print(ev["evidence_id"], len(answer["facts"]), "facts")
