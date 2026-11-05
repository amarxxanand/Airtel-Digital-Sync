"""Reset the demo to a clean state (for recording / a fresh judge run).

Deletes ONLY ``<var_dir>/udyam.db`` (+ ``-wal`` / ``-shm``) and the files in
``<var_dir>/uploads``, re-creates the schema and seeds the partner-portal demo
journeys. The Fernet key, trained model and everything else in var/ are kept.

    cd backend && .venv/bin/python -m scripts.reset_demo [--yes] [--no-seed]

Stop (or restart) a running API afterwards: SQLite keeps the old file open.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation")
    ap.add_argument("--no-seed", action="store_true", help="skip seeding the partner demo journeys")
    args = ap.parse_args(argv)

    s = get_settings()
    if s.database_url and not s.database_url.startswith("sqlite"):
        print(f"Refusing: UDYAM_DATABASE_URL points at a non-SQLite database ({s.database_url.split(':')[0]}).")
        return 2
    var = s.var_dir.resolve()
    db = Path(s.sqlalchemy_url.removeprefix("sqlite:///")).resolve()
    if db.parent != var or db.name != "udyam.db":
        print(f"Refusing: database {db} is not {var / 'udyam.db'}.")
        return 2
    targets = [p for p in (db, db.with_name("udyam.db-wal"), db.with_name("udyam.db-shm")) if p.exists()]
    uploads = var / "uploads"
    n_up = sum(1 for p in uploads.iterdir()) if uploads.is_dir() else 0

    print(f"Will delete: {', '.join(p.name for p in targets) or '(no database yet)'} and {n_up} file(s) in {uploads}")
    if not args.yes and input("Proceed? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Aborted.")
        return 1

    for p in targets:
        p.unlink()
    if uploads.is_dir():
        for p in uploads.iterdir():
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
    s.ensure_dirs()

    from app.core.db import get_sessionmaker, init_db, reset_engine

    reset_engine()
    init_db()
    print(f"Fresh database at {db}")
    if not args.no_seed:
        from app.partner.demo_seed import seed_demo_journeys

        with get_sessionmaker()() as db_s:
            out = seed_demo_journeys(db_s)
        print(f"Seeded partner demo journeys: {out.get('created', out)}")
    print("Done. Restart the API if it is running (it still holds the old database file).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
