import os
from collections.abc import Generator
from pathlib import Path

from dotenv import dotenv_values, load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

BASE_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BASE_DIR.parent

# Load env from backend/.env first, then root .env (if present).
# override=True avoids stale/empty process env vars shadowing .env values.
for env_path in (BASE_DIR / ".env", PROJECT_ROOT / ".env"):
    if env_path.exists():
        load_dotenv(env_path, override=True)
        # Defensive: tolerate UTF-8 BOM keys such as "\ufeffDATABASE_URL"
        for key, value in dotenv_values(env_path).items():
            if key and key.startswith("\ufeff"):
                os.environ[key.lstrip("\ufeff")] = value or ""

DATABASE_URL = (os.getenv("DATABASE_URL") or os.getenv("\ufeffDATABASE_URL") or "").strip()

if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL is not set. Configure it in backend/.env "
        f"(checked: {(BASE_DIR / '.env')}, {(PROJECT_ROOT / '.env')})"
    )

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
