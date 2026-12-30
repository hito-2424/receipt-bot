"""Async Tesseract OCR service with Myanmar Unicode and English support."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional

import pytesseract
from PIL import Image

logger = logging.getLogger(__name__)


class OCRService:
    """Wrapper around pytesseract that gracefully falls back if mya pack is absent."""

    def __init__(self, tesseract_cmd: str = "", preferred_languages: str = "mya+eng") -> None:
        if tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        self.preferred_languages = preferred_languages or "eng"
        self._resolved_languages: Optional[str] = None

    def resolve_languages(self) -> str:
        """Select available Tesseract languages matching preferred_languages."""
        if self._resolved_languages is not None:
            return self._resolved_languages

        try:
            installed = set(pytesseract.get_languages(config=""))
        except Exception as exc:
            logger.warning("Could not query Tesseract languages: %s", exc)
            self._resolved_languages = "eng"
            return self._resolved_languages

        wanted = [lang.strip() for lang in self.preferred_languages.split("+") if lang.strip()]
        available = [lang for lang in wanted if lang in installed]

        if not available:
            if "eng" in installed:
                available = ["eng"]
            elif installed:
                available = [sorted(installed)[0]]
            else:
                available = ["eng"]

        if set(available) != set(wanted):
            logger.warning(
                "Preferred OCR languages '%s' not fully installed (available: %s). Using '%s'.",
                self.preferred_languages,
                ", ".join(sorted(installed)),
                "+".join(available),
            )

        self._resolved_languages = "+".join(available)
        return self._resolved_languages

    async def extract_text(self, image_path: Path | str) -> str:
        """Run OCR in a worker thread to keep the Telegram event loop responsive."""
        return await asyncio.to_thread(self._extract_text_sync, Path(image_path))

    def _extract_text_sync(self, image_path: Path) -> str:
        langs = self.resolve_languages()
        custom_config = "--oem 3 --psm 6"
        try:
            with Image.open(image_path) as img:
                text = pytesseract.image_to_string(img, lang=langs, config=custom_config)
            return (text or "").strip()
        except pytesseract.TesseractError as exc:
            logger.error("Tesseract OCR error (%s): %s", langs, exc)
            return ""
        except Exception as exc:
            logger.error("Unexpected OCR error: %s", exc)
            return ""
