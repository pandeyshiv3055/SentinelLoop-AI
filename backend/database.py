import os

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./yolo_alerts.db")
_IS_SQLITE = SQLALCHEMY_DATABASE_URL.startswith("sqlite")

if _IS_SQLITE:
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"check_same_thread": False, "timeout": 30},
    )
else:
    engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)


if _IS_SQLITE:

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _add_missing_columns() -> None:
    """create_all() never alters existing tables. For long-lived SQLite databases that predate a model
    change, add any missing *nullable or defaulted* columns so the app keeps running (Alembic remains the
    canonical path: `alembic upgrade head`)."""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                col_type = col.type.compile(dialect=engine.dialect)
                default_sql = ""
                default = getattr(col.default, "arg", None)
                if default is not None and not callable(default):
                    literal = str(default).replace("'", "''")
                    default_sql = f" DEFAULT '{literal}'"
                elif not col.nullable:
                    default_sql = " DEFAULT ''"
                null_sql = "" if col.nullable else " NOT NULL"
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}{null_sql}{default_sql}'))


def init_db():
    # Import models inside init_db so metadata has all tables registered
    import backend.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    if _IS_SQLITE:
        try:
            _add_missing_columns()
        except Exception as exc:  # pragma: no cover - never block startup
            import logging

            logging.getLogger(__name__).warning("Schema self-heal skipped: %s", exc)
