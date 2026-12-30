"""Data models for parsed receipts and persisted scan records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ParsedReceipt:
    """Structured internal representation of a scanned payment receipt."""

    provider: Optional[str] = None
    amount: Optional[str] = None
    currency: Optional[str] = None
    transaction_date: Optional[str] = None
    transaction_id: Optional[str] = None
    sender_name: Optional[str] = None
    sender_account_masked: Optional[str] = None
    receiver_name: Optional[str] = None
    receiver_account_masked: Optional[str] = None
    payment_type: Optional[str] = None
    status_text: Optional[str] = None
    missing_fields: List[str] = field(default_factory=list)
    unreadable_fields: List[str] = field(default_factory=list)
    explanation_my: str = ""
    raw_ocr_text: str = ""
    source_engine: str = "ocr"  # "ai+ocr" or "ocr"
    is_blurry: bool = False
    blur_score: float = 0.0
    is_duplicate: bool = False
    duplicate_first_seen: Optional[str] = None
    duplicate_count: int = 0
    confidence_note: str = "OCR completion does not mean payment verification."

    def normalized_tx_id(self) -> Optional[str]:
        if not self.transaction_id:
            return None
        cleaned = "".join(ch for ch in self.transaction_id.upper() if ch.isalnum() or ch in "-_")
        return cleaned or None

    def to_json_dict(self) -> Dict[str, Any]:
        """Return safe structured JSON dict for internal use and storage."""
        return {
            "provider": self.provider,
            "amount": self.amount,
            "currency": self.currency,
            "transaction_date": self.transaction_date,
            "transaction_id": self.transaction_id,
            "sender_name": self.sender_name,
            "sender_account_masked": self.sender_account_masked,
            "receiver_name": self.receiver_name,
            "receiver_account_masked": self.receiver_account_masked,
            "payment_type": self.payment_type,
            "status_text": self.status_text,
            "missing_fields": list(self.missing_fields),
            "unreadable_fields": list(self.unreadable_fields),
            "explanation_my": self.explanation_my,
            "source_engine": self.source_engine,
            "is_blurry": self.is_blurry,
            "blur_score": round(self.blur_score, 2),
            "is_duplicate": self.is_duplicate,
            "duplicate_first_seen": self.duplicate_first_seen,
            "duplicate_count": self.duplicate_count,
            "verified": False,
            "confidence_note": self.confidence_note,
        }


@dataclass
class ScanRecord:
    """Row representation of a stored receipt scan."""

    id: int
    user_id: int
    chat_id: int
    username: Optional[str]
    provider: Optional[str]
    amount: Optional[str]
    currency: Optional[str]
    transaction_date: Optional[str]
    transaction_id: Optional[str]
    sender_name: Optional[str]
    receiver_name: Optional[str]
    payment_type: Optional[str]
    status_text: Optional[str]
    is_duplicate: bool
    is_blurry: bool
    source_engine: str
    verification_status: str
    created_at: str
