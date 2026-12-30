"""Security validators, image magic-byte checks, and sensitive data masking."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, UnidentifiedImageError

ALLOWED_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})
ALLOWED_MIME_TYPES = frozenset({"image/jpeg", "image/jpg", "image/png"})
ALLOWED_PIL_FORMATS = frozenset({"JPEG", "PNG"})

# Match phone/account-like digit sequences (8 to 20 digits with optional separators)
_SENSITIVE_NUMBER_RE = re.compile(r"(?<!\d)(\+?959|09|\d{3,4})[\s\-]?(\d{3,10})[\s\-]?(\d{3,4})(?!\d)")
_LONG_DIGITS_RE = re.compile(r"(?<!\d)(\d{3})\d{4,14}(\d{4})(?!\d)")


def validate_image_metadata(
    file_name: Optional[str],
    mime_type: Optional[str],
    file_size: Optional[int],
    max_size_bytes: int,
) -> Tuple[bool, str]:
    """Validate uploaded document/photo metadata before downloading."""
    if file_size is not None and file_size > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        return False, f"ဖိုင်အရွယ်အစား ကြီးလွန်းပါသည်။ အများဆုံး {max_mb:.0f} MB အထိသာ လက်ခံပါသည်။"

    if file_name:
        ext = Path(file_name).suffix.lower()
        if ext and ext not in ALLOWED_EXTENSIONS:
            return False, "JPG, JPEG, PNG ပုံဖိုင်များကိုသာ လက်ခံပါသည်။"

    if mime_type and mime_type.lower() not in ALLOWED_MIME_TYPES:
        return False, "Unsupported image MIME type. JPG, JPEG သို့မဟုတ် PNG ပုံဖိုင်ပို့ပေးပါ။"

    return True, "OK"


def validate_image_file(file_path: Path | str, max_size_bytes: int) -> Tuple[bool, str]:
    """Verify actual image file integrity, format, size, and dimensions."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        return False, "ပုံဖိုင်ကို ရှာမတွေ့ပါ။"

    size = path.stat().st_size
    if size == 0:
        return False, "ပုံဖိုင်သည် အလွတ် (0 bytes) ဖြစ်နေပါသည်။"
    if size > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        return False, f"ဖိုင်အရွယ်အစား ကြီးလွန်းပါသည်။ အများဆုံး {max_mb:.0f} MB အထိသာ လက်ခံပါသည်။"

    # Check magic bytes directly
    with path.open("rb") as f:
        header = f.read(16)
    is_jpeg = header.startswith(b"\xff\xd8\xff")
    is_png = header.startswith(b"\x89PNG\r\n\x1a\n")
    if not (is_jpeg or is_png):
        return False, "တရားဝင် JPG/JPEG/PNG ပုံဖိုင် မဟုတ်ပါ။"

    try:
        with Image.open(path) as img:
            img_format = (img.format or "").upper()
            if img_format not in ALLOWED_PIL_FORMATS:
                return False, "JPG, JPEG, PNG ပုံဖိုင်များကိုသာ လက်ခံပါသည်။"
            width, height = img.size
            if width < 100 or height < 100:
                return False, "ပုံအရွယ်အစား သေးလွန်းပါသည်။ ပိုမိုကြည်လင်သော receipt ပုံပို့ပေးပါ။"
            if width > 10000 or height > 10000:
                return False, "ပုံအရွယ်အစား (resolution) ကြီးလွန်းပါသည်။"
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        return False, "ပုံဖိုင် ပျက်စီးနေပါသည် သို့မဟုတ် ဖတ်ရှု၍မရပါ။"

    return True, "OK"


def mask_account_number(value: Optional[str]) -> Optional[str]:
    """Mask phone numbers and bank account numbers while keeping last 4 digits."""
    if not value:
        return None
    raw = str(value).strip()
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 6:
        return raw
    visible_tail = digits[-4:]
    visible_head = digits[:2] if raw.startswith(("09", "+9")) else ""
    masked_len = max(3, len(digits) - len(visible_head) - len(visible_tail))
    prefix = "+" if raw.startswith("+") else ""
    return f"{prefix}{visible_head}{'*' * masked_len}{visible_tail}"


def mask_sensitive_text(text: str) -> str:
    """Mask long phone/account sequences embedded inside free text."""
    if not text:
        return ""

    def _replace_long(match: re.Match[str]) -> str:
        full = match.group(0)
        return mask_account_number(full) or full

    return _LONG_DIGITS_RE.sub(_replace_long, text)


def sanitize_log_text(text: str, secrets: Tuple[str, ...] = ()) -> str:
    """Strip secrets/tokens from log or error messages before emitting."""
    cleaned = str(text)
    for secret in secrets:
        if secret and len(secret) >= 6:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    return mask_sensitive_text(cleaned)
