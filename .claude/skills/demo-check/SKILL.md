---
name: demo-check
description: Pre-demo checklist for Pixel. Runs the full live demo flow (portfolio, Leo's case, paste new email, approve action, Technical Lead confirm for Eva) against the running API and confirms it works offline.
---

# Demo check

Assumes the server is running (`uvicorn app.main:app --reload`) at http://localhost:8000.

1. **Tests:** `pytest -q` is green.
2. **Meta:** `curl -s localhost:8000/api/meta` shows the reference date and `mock_mode`.
3. **Portfolio:** `curl -s localhost:8000/api/cases` returns 10 cases; Leo (ONB-002) is Blocked; Iris (ONB-007) is "Can't judge yet".
4. **Leo's case:** `curl -s localhost:8000/api/cases/ONB-002` has 3 access systems, VPN usable, Orion and Helix not.
5. **Live moment:**
   ```bash
   curl -s -X POST localhost:8000/api/cases/ONB-002/evidence/preview -H "Content-Type: application/json" \
     -d '{"text":"Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221.","from_role":"Access Support","date":"2026-10-15"}'
   ```
   returns 2 facts with quotes; the same body to `/api/cases/ONB-002/evidence` returns Orion usable, only the Helix blocker left,
   and a `changed` list.
6. **Approve an action:** POST `/api/actions/<action_id>/decision` with `{"decision":"approve"}` returns `sent: false`.
7. **Technical Lead:** POST `/api/cases/ONB-005/readiness` with `{"decision":"confirm"}` returns `confirmed`;
   `{"decision":"override","level":"Ready"}` without a reason returns 400.
8. **Offline:** set `LLM_PROVIDER=mock`, restart, repeat step 5. It must still work.
9. **UI:** open http://localhost:8000 (use http, not https), click Leo, check the browser console (F12) for errors.
10. **Safety:** `git status` shows no `.env`; `git grep -n "API_KEY=" -- ':!.env.example'` returns nothing.

Report a short pass/fail list. If something fails, name the step and the exact error.
