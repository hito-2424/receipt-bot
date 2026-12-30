"""Async AI Vision API analyzer supporting Claude and OpenAI-compatible models."""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
import re
from pathlib import Path
from typing import Any, Dict, Optional

import httpx

from utils.validators import sanitize_log_text

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a careful Myanmar payment receipt reader (KBZPay, WavePay, AYA Pay, CB Pay, OK$, UAB Pay, OnePay, etc.).
Read the provided receipt image and OCR text carefully. Both Myanmar Unicode and English may appear.

STRICT RULES:
1. Extract ONLY information that is visibly present on the receipt. NEVER invent, guess, or fabricate missing details.
2. Use JSON null for any field that is missing or cannot be read confidently.
3. List missing field names in "missing_fields" and blurry/partial/unreadable field names in "unreadable_fields".
4. Mask sensitive account/phone numbers (keep at most the last 4 digits, e.g., 09***6789).
5. Write a concise, helpful Burmese explanation in "explanation_my" explaining what the receipt shows and noting any missing/unreadable fields.
6. NEVER claim that a screenshot is genuine or that payment verification succeeded. Explicitly note that OCR reading does not verify payment.

Return ONLY valid JSON with this exact schema (no markdown fences):
{
  "provider": string or null,
  "amount": string or null,
  "currency": string or null,
  "transaction_date": string or null,
  "transaction_id": string or null,
  "sender_name": string or null,
  "sender_account_masked": string or null,
  "receiver_name": string or null,
  "receiver_account_masked": string or null,
  "payment_type": string or null,
  "status_text": string or null,
  "missing_fields": [string],
  "unreadable_fields": [string],
  "explanation_my": string
}"""


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Extract and parse a JSON object from an AI model text response."""
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    # Strip optional markdown code fences
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]

    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        logger.warning("Failed to parse JSON object from AI response")
        return None


class AIVisionAnalyzer:
    """Calls Claude or OpenAI-compatible Vision APIs asynchronously via httpx."""

    def __init__(
        self,
        provider: str = "claude",
        api_key: str = "",
        model: str = "claude-3-5-sonnet-20241022",
        base_url: str = "",
        timeout_seconds: float = 45.0,
    ) -> None:
        self.provider = (provider or "none").strip().lower()
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip()
        self.base_url = (base_url or "").strip().rstrip("/")
        self.timeout_seconds = timeout_seconds

    @property
    def is_enabled(self) -> bool:
        return self.provider in {"claude", "openai"} and bool(self.api_key)

    def _encode_image(self, image_path: Path) -> tuple[str, str]:
        mime_type, _ = mimetypes.guess_type(str(image_path))
        if mime_type not in {"image/jpeg", "image/png"}:
            mime_type = "image/jpeg"
        b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
        return mime_type, b64

    async def analyze_receipt(
        self,
        image_path: Path | str,
        ocr_text: str,
        is_blurry: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Analyze receipt image + OCR text and return structured JSON dict or None."""
        if not self.is_enabled:
            logger.info("AI Vision API disabled (provider=%s, key_present=%s)", self.provider, bool(self.api_key))
            return None

        path = Path(image_path)
        if not path.exists():
            return None

        mime_type, b64_data = self._encode_image(path)
        user_text = (
            f"Image blur warning: {'YES (image appears blurry)' if is_blurry else 'NO'}\n"
            f"Extracted OCR text:\n{ocr_text or '(No OCR text extracted)'}\n\n"
            "Please extract the receipt fields into the required JSON schema."
        )

        try:
            if self.provider == "claude":
                raw_response = await self._call_claude(mime_type, b64_data, user_text)
            elif self.provider == "openai":
                raw_response = await self._call_openai_compatible(mime_type, b64_data, user_text)
            else:
                return None
            return _extract_json_object(raw_response)
        except Exception as exc:
            safe_err = sanitize_log_text(str(exc), secrets=(self.api_key,))
            logger.error("AI Vision API request failed (%s): %s", self.provider, safe_err)
            return None

    async def _call_claude(self, mime_type: str, b64_data: str, user_text: str) -> str:
        endpoint = f"{self.base_url}/v1/messages" if self.base_url else "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self.model or "claude-3-5-sonnet-20241022",
            "max_tokens": 1024,
            "temperature": 0,
            "system": _SYSTEM_PROMPT,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": mime_type,
                                "data": b64_data,
                            },
                        },
                        {"type": "text", "text": user_text},
                    ],
                }
            ],
        }
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        blocks = data.get("content", [])
        texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        return "\n".join(texts).strip()

    async def _call_openai_compatible(self, mime_type: str, b64_data: str, user_text: str) -> str:
        endpoint = (
            f"{self.base_url}/chat/completions"
            if self.base_url
            else "https://api.openai.com/v1/chat/completions"
        )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "content-type": "application/json",
        }
        payload = {
            "model": self.model or "gpt-4o-mini",
            "max_tokens": 1024,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_text},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{b64_data}"},
                        },
                    ],
                },
            ],
        }
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        choices = data.get("choices", [])
        if not choices:
            return ""
        content = choices[0].get("message", {}).get("content", "")
        return content if isinstance(content, str) else ""
