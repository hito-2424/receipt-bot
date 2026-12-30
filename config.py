"""Application configuration loaded securely from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _parse_int_set(raw: str) -> FrozenSet[int]:
    result: set[int] = set()
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        if token.lstrip("-").isdigit():
            result.add(int(token))
    return frozenset(result)


def _parse_bool(raw: str, default: bool = True) -> bool:
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return default


@dataclass(frozen=True)
class Settings:
    """Immutable application settings."""

    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip())
    ai_provider: str = field(default_factory=lambda: os.getenv("AI_PROVIDER", "claude").strip().lower())
    ai_api_key: str = field(
        default_factory=lambda: (
            os.getenv("AI_API_KEY", "").strip()
            or os.getenv("ANTHROPIC_API_KEY", "").strip()
            or os.getenv("OPENAI_API_KEY", "").strip()
        )
    )
    ai_model: str = field(default_factory=lambda: os.getenv("AI_MODEL", "claude-3-5-sonnet-20241022").strip())
    ai_base_url: str = field(default_factory=lambda: os.getenv("AI_BASE_URL", "").strip())
    ai_timeout_seconds: float = field(
        default_factory=lambda: float(os.getenv("AI_TIMEOUT_SECONDS", "45").strip() or "45")
    )

    database_path: Path = field(
        default_factory=lambda: Path(os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "receipts.db"))).expanduser()
    )
    temp_dir: Path = field(
        default_factory=lambda: Path(os.getenv("TEMP_DIR", str(BASE_DIR / "tmp_receipts"))).expanduser()
    )
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").strip().upper())

    tesseract_cmd: str = field(default_factory=lambda: os.getenv("TESSERACT_CMD", "").strip())
    ocr_languages: str = field(default_factory=lambda: os.getenv("OCR_LANGUAGES", "mya+eng").strip())

    max_image_size_mb: float = field(
        default_factory=lambda: float(os.getenv("MAX_IMAGE_SIZE_MB", "10").strip() or "10")
    )
    blur_threshold: float = field(
        default_factory=lambda: float(os.getenv("BLUR_THRESHOLD", "60.0").strip() or "60.0")
    )

    admin_user_ids: FrozenSet[int] = field(
        default_factory=lambda: _parse_int_set(os.getenv("ADMIN_USER_IDS", ""))
    )
    authorized_user_ids: FrozenSet[int] = field(
        default_factory=lambda: _parse_int_set(os.getenv("AUTHORIZED_USER_IDS", ""))
    )
    allow_all_users: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("ALLOW_ALL_USERS", "true"), default=True)
    )
    scanning_enabled_default: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("SCANNING_ENABLED", "true"), default=True)
    )
    bot_name: str = field(default_factory=lambda: os.getenv("BOT_NAME", "KPay AI Receipt Scanner Bot").strip())
    default_language: str = field(default_factory=lambda: os.getenv("DEFAULT_LANGUAGE", "my").strip().lower())

    @property
    def max_image_size_bytes(self) -> int:
        return int(self.max_image_size_mb * 1024 * 1024)

    def ensure_directories(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.temp_dir.mkdir(parents=True, exist_ok=True)

    def validate(self, require_bot_token: bool = True) -> None:
        if require_bot_token and not self.telegram_bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN is required in .env")
        if self.max_image_size_mb <= 0 or self.max_image_size_mb > 50:
            raise ValueError("MAX_IMAGE_SIZE_MB must be between 0 and 50")
        if self.ai_provider not in {"claude", "openai", "none"}:
            raise ValueError("AI_PROVIDER must be one of: claude, openai, none")


settings = Settings()
