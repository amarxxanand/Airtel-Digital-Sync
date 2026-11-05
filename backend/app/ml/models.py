"""ORM models for the ml module (shared Base from app.core.db).

OWNERSHIP: ml-partner agent. Imported by app.core.db.init_db().
Use string IDs for cross-module references (no foreign keys).
"""

from app.core.db import Base  # noqa: F401
