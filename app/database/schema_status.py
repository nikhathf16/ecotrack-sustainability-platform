from sqlalchemy import bindparam, inspect, text
from sqlalchemy.orm import Session


HOUSEHOLD_TABLES = (
    "households",
    "household_memberships",
    "household_invitations",
    "household_audit_events",
)
REQUIRED_HOUSEHOLD_MIGRATION = "20261204_0005"


def household_schema_available(db: Session) -> bool:
    bind = db.get_bind()
    if bind.dialect.name == "postgresql":
        existing_tables = set(
            db.execute(
                text(
                    "SELECT c.relname FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') "
                    "AND c.relname IN :table_names"
                ).bindparams(bindparam("table_names", expanding=True)),
                {"table_names": HOUSEHOLD_TABLES},
            ).scalars()
        )
        return set(HOUSEHOLD_TABLES).issubset(existing_tables)

    inspector = inspect(bind)
    return all(inspector.has_table(table) for table in HOUSEHOLD_TABLES)
