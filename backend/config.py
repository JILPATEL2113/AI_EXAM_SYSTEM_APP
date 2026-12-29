"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

FRONTEND_DIR = BASE_DIR / "frontend"
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


class Settings:
    """Mutable runtime settings so instructors can configure Gemini API key at runtime."""

    def __init__(self) -> None:
        self.db_path: Path = self._resolve_db_path(os.getenv("DB_PATH", "data/exam_system.db"))
        self.jwt_secret: str = os.getenv("JWT_SECRET") or self._load_or_create_secret()
        self.jwt_algorithm: str = "HS256"
        self.jwt_expire_hours: int = int(os.getenv("JWT_EXPIRE_HOURS", "24"))
        self.gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
        self.gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

    @staticmethod
    def _resolve_db_path(raw: str) -> Path:
        p = Path(raw)
        if not p.is_absolute():
            p = BASE_DIR / p
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @staticmethod
    def _load_or_create_secret() -> str:
        secret_file = DATA_DIR / ".jwt_secret"
        if secret_file.exists():
            val = secret_file.read_text(encoding="utf-8").strip()
            if val:
                return val
        val = secrets.token_urlsafe(48)
        secret_file.write_text(val, encoding="utf-8")
        return val

    @property
    def ai_mode(self) -> str:
        return "gemini" if bool(self.gemini_api_key) else "local_nlp"


settings = Settings()
