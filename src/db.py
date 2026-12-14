import os
from pathlib import Path
from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

load_dotenv()

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL não configurada nas variáveis de ambiente.")
    return url


@contextmanager
def get_connection():
    conn = psycopg.connect(get_database_url(), row_factory=dict_row)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def run_migrations() -> list[str]:
    """Executa arquivos .sql ordenados na pasta migrations/ de forma idempotente."""
    applied = []
    if not MIGRATIONS_DIR.exists():
        return applied

    sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version VARCHAR(100) PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
            """)
            for sql_file in sql_files:
                cur.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = %s;",
                    (sql_file.name,),
                )
                if cur.fetchone():
                    continue
                sql_content = sql_file.read_text(encoding="utf-8")
                cur.execute(sql_content)
                cur.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s);",
                    (sql_file.name,),
                )
                applied.append(sql_file.name)
    return applied