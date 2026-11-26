"""Seed the SQLite database (data/pixel.db, or PIXEL_DB).

  python scripts/seed.py                    # the 10 real cases + 1000 synthetic people (seed 42)
  python scripts/seed.py --synthetic 0      # only the 10 real cases
  python scripts/seed.py --reset            # delete the database first (also removes your saved decisions)

The 10 real cases come from data/tracker.csv and data/evidence.json; their facts are extracted once
(LLM_PROVIDER=mock uses the cached answers in data/llm_cache). Synthetic people are fictional, generated
with a fixed random seed and no LLM calls; they are marked synthetic = 1 and replaced on every run.
"""
import argparse
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--synthetic", type=int, default=1000, help="number of fictional people (default 1000)")
    ap.add_argument("--seed", type=int, default=42, help="random seed (default 42)")
    ap.add_argument("--reset", action="store_true", help="delete the database first")
    ap.add_argument("--db", help="database path (default data/pixel.db or PIXEL_DB)")
    args = ap.parse_args()
    if args.db:
        os.environ["PIXEL_DB"] = args.db
    os.environ.setdefault("LLM_PROVIDER", "mock")

    from dotenv import load_dotenv
    load_dotenv()
    from app import db, pipeline, synthetic

    path = db.path()
    if args.reset and path.exists():
        path.unlink()
        print(f"Deleted {path}")
    t = time.perf_counter()
    with db.session() as conn:                       # creates the schema and the 10 real cases if missing
        removed = db.delete_synthetic(conn)
        people = synthetic.generate(args.synthetic, args.seed)
        synthetic.load(conn, people)
        pipeline.refresh_all(conn)                   # stable action ids and current milestones for everyone
        rows = pipeline.run_all(None, conn)
    real = sum(1 for r in rows if not r["synthetic"])
    pace = Counter(r["pace"] for r in rows if r["synthetic"])
    print(f"Database: {path}")
    print(f"Real cases: {real}. Synthetic people: {len(rows) - real} (replaced {removed}, seed {args.seed}).")
    if pace:
        print("Synthetic pace: " + ", ".join(f"{k} {pace[k]}" for k in ("ahead", "on_track", "behind", "cant_tell")))
    print(f"Done in {time.perf_counter() - t:.1f}s")


if __name__ == "__main__":
    main()
