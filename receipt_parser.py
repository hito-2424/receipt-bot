"""Receipt parser combining AI JSON output with regex/OCR fallback and Burmese formatter."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from database.models import ParsedReceipt
from utils.validators import mask_account_number

# Myanmar numeral -> ASCII digit translation table
_MY_DIGITS = str.maketrans("၀၁၂၃၄၅၆၇၈၉", "0123456789")

_PROVIDER_PATTERNS = [
    ("KBZPay", re.compile(r"\b(KBZ\s*Pay|KPay|KBZPay)\b|ကေဘီဇက်ပေး", re.IGNORECASE)),
    ("WavePay", re.compile(r"\b(Wave\s*Pay|WavePay|Wave\s*Money)\b|ဝေ့ဖ်ပေး", re.IGNORECASE)),
    ("AYA Pay", re.compile(r"\b(AYA\s*Pay|AYAPay)\b|ဧရာပေး", re.IGNORECASE)),
    ("CB Pay", re.compile(r"\b(CB\s*Pay|CBPay)\b|စီဘီပေး", re.IGNORECASE)),
    ("OK$", re.compile(r"\bOK\s*\$|\bOK\s*Dollar\b", re.IGNORECASE)),
    ("uabpay", re.compile(r"\buab\s*pay\b", re.IGNORECASE)),
    ("OnePay", re.compile(r"\bOne\s*Pay\b", re.IGNORECASE)),
]

_AMOUNT_PATTERNS = [
    re.compile(r"([+-]?\s?\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?)\s*(Ks|MMK|Kyats?|ကျပ်)", re.IGNORECASE),
    re.compile(r"([+-]?\s?\d{3,}(?:\.\d{1,2})?)\s*(Ks|MMK|Kyats?|ကျပ်)", re.IGNORECASE),
    re.compile(r"(?:Amount|Total|ငွေပမာဏ)\s*[:\-]?\s*([+-]?\s?\d[\d,]*(?:\.\d{1,2})?)\s*(Ks|MMK|ကျပ်)?", re.IGNORECASE),
]

_DATE_PATTERNS = [
    re.compile(r"\b(\d{2}[/\-.]\d{2}[/\-.]\d{4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s?[APMapm]{2})?)?)\b"),
    re.compile(r"\b(\d{4}[/\-.]\d{2}[/\-.]\d{2}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)\b"),
]

_TX_ID_PATTERNS = [
    re.compile(
        r"(?:Transaction\s*(?:ID|No\.?|Number)|Trans(?:action)?\s*ID|Ref(?:erence)?\s*(?:ID|No\.?|Number)|TXN\s*ID|ငွေလွှဲအမှတ်|လွှဲပြောင်းမှုအမှတ်)"
        r"\s*[:\-#]?\s*([A-Z0-9][A-Z0-9\-_]{5,34})",
        re.IGNORECASE,
    ),
]

_SENDER_PATTERNS = [
    re.compile(r"(?:From|Sender|Transfer\s*From|ပေးပို့သူ|ငွေလွှဲသူ)\s*[:\-]?\s*([^\n\r]{2,60})", re.IGNORECASE),
]

_RECEIVER_PATTERNS = [
    re.compile(r"(?:To|Receiver|Transfer\s*To|Recipient|လက်ခံသူ|ငွေလက်ခံသူ)\s*[:\-]?\s*([^\n\r]{2,60})", re.IGNORECASE),
]

_TYPE_PATTERNS = [
    re.compile(r"(?:Transaction\s*Type|Payment\s*Type|Type|အမျိုးအစား)\s*[:\-]?\s*([^\n\r]{2,40})", re.IGNORECASE),
]

_STATUS_PATTERNS = [
    re.compile(r"\b(Transaction\s+Successful|Payment\s+Successful|Successful|Success|Completed|Pending|Failed)\b", re.IGNORECASE),
    re.compile(r"(ငွေလွှဲပြီးစီးပါပြီ|အောင်မြင်ပါသည်|မအောင်မြင်ပါ|စောင့်ဆိုင်းနေသည်)"),
]

_PHONE_PATTERN = re.compile(r"(\+?95\s?9\d{7,9}|09\d{7,9})")

_CORE_FIELDS = (
    "provider",
    "amount",
    "transaction_date",
    "transaction_id",
    "receiver_name",
    "payment_type",
)

_FIELD_LABELS_MY = {
    "provider": "Provider / ဘဏ်",
    "amount": "Amount / ပမာဏ",
    "currency": "Currency / ငွေကြေး",
    "transaction_date": "Date & Time / ရက်စွဲ",
    "transaction_id": "Transaction ID / လွှဲအမှတ်",
    "sender_name": "Sender / ပေးပို့သူ",
    "receiver_name": "Receiver / လက်ခံသူ",
    "payment_type": "Type / အမျိုးအစား",
    "status_text": "Status / အခြေအနေ",
}


def _clean_optional_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"null", "none", "n/a", "unknown", "unreadable"}:
        return None
    return text[:120]


def _split_name_and_account(raw: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not raw:
        return None, None
    phone_match = _PHONE_PATTERN.search(raw)
    account_masked = None
    cleaned_name = raw.strip(" :-–•()")
    if phone_match:
        phone = phone_match.group(1)
        account_masked = mask_account_number(phone)
        cleaned_name = cleaned_name.replace(phone, "").strip(" :-–•()")
    return (cleaned_name or None), account_masked


def normalize_currency(raw_currency: Optional[str], raw_amount: Optional[str] = None) -> Optional[str]:
    combined = f"{raw_currency or ''} {raw_amount or ''}".upper()
    if any(tok in combined for tok in ("KS", "MMK", "KYAT", "ကျပ်")):
        return "Ks"
    if "USD" in combined or "$" in combined:
        return "USD"
    return _clean_optional_str(raw_currency)


def _format_display_amount(amount: Optional[str], currency: Optional[str]) -> str:
    if not amount:
        return "မတွေ့ရှိပါ"
    cleaned = amount.translate(_MY_DIGITS).strip()
    if currency and currency.lower() not in cleaned.lower():
        return f"{cleaned} {currency}"
    return cleaned


class ReceiptParser:
    """Builds a structured ParsedReceipt from AI Vision JSON and/or OCR text."""

    def parse_from_ocr(self, ocr_text: str, is_blurry: bool = False, blur_score: float = 0.0) -> ParsedReceipt:
        """Deterministic OCR fallback parser supporting Myanmar Unicode and English."""
        normalized_text = (ocr_text or "").translate(_MY_DIGITS)

        provider = None
        for name, pattern in _PROVIDER_PATTERNS:
            if pattern.search(normalized_text):
                provider = name
                break

        amount = None
        currency = None
        for pattern in _AMOUNT_PATTERNS:
            match = pattern.search(normalized_text)
            if match:
                amount = match.group(1).strip().lstrip("+").strip()
                currency = normalize_currency(match.group(2) if match.lastindex and match.lastindex >= 2 else None, amount)
                break

        tx_date = None
        for pattern in _DATE_PATTERNS:
            match = pattern.search(normalized_text)
            if match:
                tx_date = match.group(1).strip()
                break

        tx_id = None
        for pattern in _TX_ID_PATTERNS:
            match = pattern.search(normalized_text)
            if match:
                tx_id = match.group(1).strip()
                break

        sender_raw = None
        for pattern in _SENDER_PATTERNS:
            match = pattern.search(normalized_text)
            if match:
                sender_raw = match.group(1).strip()
                break
        sender_name, sender_acc_masked = _split_name_and_account(sender_raw)

        receiver_raw = None
        for pattern in _RECEIVER_PATTERNS:
            match = pattern.search(normalized_text)
            if match:
                receiver_raw = match.group(1).strip()
                break
        receiver_name, receiver_acc_masked = _split_name_and_account(receiver_raw)

        payment_type = None
        for pattern in _TYPE_PATTERNS:
            match = pattern.search(normalized_text)
            if match:
                payment_type = match.group(1).strip()
                break
        if not payment_type and re.search(r"\b(Transfer|Cash\s*In|Cash\s*Out|Payment|Bill|Top[\-\s]?Up)\b", normalized_text, re.IGNORECASE):
            m = re.search(r"\b(Transfer|Cash\s*In|Cash\s*Out|Payment|Bill|Top[\-\s]?Up)\b", normalized_text, re.IGNORECASE)
            if m:
                payment_type = m.group(1).strip().title()

        status_text = None
        for pattern in _STATUS_PATTERNS:
            match = pattern.search(normalized_text)
            if match:
                status_text = match.group(1).strip()
                break

        receipt = ParsedReceipt(
            provider=provider,
            amount=amount,
            currency=currency or ("Ks" if amount else None),
            transaction_date=tx_date,
            transaction_id=tx_id,
            sender_name=sender_name,
            sender_account_masked=sender_acc_masked,
            receiver_name=receiver_name,
            receiver_account_masked=receiver_acc_masked,
            payment_type=payment_type,
            status_text=status_text,
            raw_ocr_text=ocr_text or "",
            source_engine="ocr",
            is_blurry=is_blurry,
            blur_score=blur_score,
        )
        self._populate_missing_and_explanation(receipt)
        return receipt

    def merge_ai_and_ocr(
        self,
        ai_data: Optional[Dict[str, Any]],
        ocr_text: str,
        is_blurry: bool = False,
        blur_score: float = 0.0,
    ) -> ParsedReceipt:
        """Prefer AI Vision structured JSON while never inventing missing fields."""
        ocr_receipt = self.parse_from_ocr(ocr_text, is_blurry=is_blurry, blur_score=blur_score)
        if not ai_data:
            return ocr_receipt

        ai_sender_name, ai_sender_acc = _split_name_and_account(_clean_optional_str(ai_data.get("sender_name")))
        ai_recv_name, ai_recv_acc = _split_name_and_account(_clean_optional_str(ai_data.get("receiver_name")))

        sender_masked = mask_account_number(_clean_optional_str(ai_data.get("sender_account_masked"))) or ai_sender_acc or ocr_receipt.sender_account_masked
        recv_masked = mask_account_number(_clean_optional_str(ai_data.get("receiver_account_masked"))) or ai_recv_acc or ocr_receipt.receiver_account_masked

        raw_amount = _clean_optional_str(ai_data.get("amount")) or ocr_receipt.amount
        raw_currency = _clean_optional_str(ai_data.get("currency")) or ocr_receipt.currency
        currency = normalize_currency(raw_currency, raw_amount)

        missing_from_ai = ai_data.get("missing_fields") if isinstance(ai_data.get("missing_fields"), list) else []
        unreadable_from_ai = ai_data.get("unreadable_fields") if isinstance(ai_data.get("unreadable_fields"), list) else []

        merged = ParsedReceipt(
            provider=_clean_optional_str(ai_data.get("provider")) or ocr_receipt.provider,
            amount=raw_amount,
            currency=currency,
            transaction_date=_clean_optional_str(ai_data.get("transaction_date")) or ocr_receipt.transaction_date,
            transaction_id=_clean_optional_str(ai_data.get("transaction_id")) or ocr_receipt.transaction_id,
            sender_name=ai_sender_name or ocr_receipt.sender_name,
            sender_account_masked=sender_masked,
            receiver_name=ai_recv_name or ocr_receipt.receiver_name,
            receiver_account_masked=recv_masked,
            payment_type=_clean_optional_str(ai_data.get("payment_type")) or ocr_receipt.payment_type,
            status_text=_clean_optional_str(ai_data.get("status_text")) or ocr_receipt.status_text,
            missing_fields=[str(x).strip() for x in missing_from_ai if str(x).strip()],
            unreadable_fields=[str(x).strip() for x in unreadable_from_ai if str(x).strip()],
            explanation_my=_clean_optional_str(ai_data.get("explanation_my")) or "",
            raw_ocr_text=ocr_text or "",
            source_engine="ai+ocr",
            is_blurry=is_blurry,
            blur_score=blur_score,
        )
        self._populate_missing_and_explanation(merged)
        return merged

    def _populate_missing_and_explanation(self, receipt: ParsedReceipt) -> None:
        missing_set: List[str] = list(receipt.missing_fields)
        for field_name in _CORE_FIELDS:
            if not getattr(receipt, field_name):
                if field_name not in missing_set:
                    missing_set.append(field_name)
        receipt.missing_fields = missing_set

        if receipt.is_blurry and not receipt.unreadable_fields:
            receipt.unreadable_fields = [f for f in _CORE_FIELDS if not getattr(receipt, f)]

        if not receipt.explanation_my:
            parts: List[str] = []
            if receipt.provider and receipt.amount:
                amt = _format_display_amount(receipt.amount, receipt.currency)
                parts.append(f"ဤပုံသည် {receipt.provider} ငွေလွှဲပြေစာဖြစ်ပြီး ပမာဏ {amt} ကို ဖတ်ရှုတွေ့ရှိပါသည်။")
            elif receipt.provider:
                parts.append(f"ဤပုံသည် {receipt.provider} ပြေစာဖြစ်နိုင်သော်လည်း အချက်အလက်အချို့ မပြည့်စုံပါ။")
            else:
                parts.append("ပြေစာအချက်အလက်များကို အပြည့်အစုံ ဖတ်ရှု၍မရပါ။")

            if receipt.is_blurry:
                parts.append("ပုံဝါးနေသဖြင့် ပိုမိုကြည်လင်သော screenshot ကို ထပ်မံပို့ပေးပါ။")
            elif receipt.missing_fields:
                labels = [_FIELD_LABELS_MY.get(f, f) for f in receipt.missing_fields[:4]]
                parts.append(f"မတွေ့ရှိသော/မသဲကွဲသော အကွက်များ: {', '.join(labels)}။")
            receipt.explanation_my = " ".join(parts)


def format_burmese_receipt_reply(receipt: ParsedReceipt) -> str:
    """Format a clean, organized Burmese Telegram response for a scanned receipt."""
    lines: List[str] = [
        "🧾 Receipt Scan Result",
        "",
        f"🏦 Provider: {receipt.provider or 'မတွေ့ရှိပါ'}",
        f"💰 Amount: {_format_display_amount(receipt.amount, receipt.currency)}",
        f"📅 Date: {receipt.transaction_date or 'မတွေ့ရှိပါ'}",
    ]

    if receipt.sender_name or receipt.sender_account_masked:
        sender_disp = receipt.sender_name or "မတွေ့ရှိပါ"
        if receipt.sender_account_masked:
            sender_disp = f"{sender_disp} ({receipt.sender_account_masked})"
        lines.append(f"📤 Sender: {sender_disp}")

    recv_disp = receipt.receiver_name or "မတွေ့ရှိပါ"
    if receipt.receiver_account_masked:
        recv_disp = f"{recv_disp} ({receipt.receiver_account_masked})"
    lines.append(f"👤 Receiver: {recv_disp}")

    lines.append(f"🔖 Transaction ID: {receipt.transaction_id or 'မတွေ့ရှိပါ'}")
    lines.append(f"💳 Type: {receipt.payment_type or 'မတွေ့ရှိပါ'}")

    if receipt.status_text:
        lines.append(f"📌 Status Text: {receipt.status_text}")

    if receipt.is_duplicate:
        first_seen = receipt.duplicate_first_seen or "ယခင်အချိန်"
        lines.extend(
            [
                "",
                f"⚠️ Duplicate Warning: ဤ Transaction ID ကို ယခင်က စကင်န်ဖတ်ပြီးသားဖြစ်ပါသည် ({receipt.duplicate_count} ကြိမ်၊ ပထမဆုံးတွေ့ရှိချိန်: {first_seen})။",
            ]
        )

    if receipt.is_blurry:
        lines.extend(
            [
                "",
                "⚠️ Image Quality Warning: ပုံအရည်အသွေး ဝါးနေပါသည်။ ပိုမိုကြည်လင်သော receipt ပုံကို ပြန်လည်ပို့ပေးပါ။",
            ]
        )

    if receipt.unreadable_fields:
        unreadable_labels = [_FIELD_LABELS_MY.get(f, f) for f in receipt.unreadable_fields]
        lines.append(f"🔎 Unreadable Fields: {', '.join(unreadable_labels)}")
    elif receipt.missing_fields:
        missing_labels = [_FIELD_LABELS_MY.get(f, f) for f in receipt.missing_fields]
        lines.append(f"ℹ️ Missing Fields: {', '.join(missing_labels)}")

    if receipt.explanation_my:
        lines.extend(["", f"🤖 AI Explanation: {receipt.explanation_my}"])

    lines.extend(
        [
            "",
            "✅ OCR Reading Completed",
            "",
            "Note: OCR completion does not mean payment verification.",
            "မှတ်ချက်: ဤအဖြေသည် ပုံမှစာသားဖတ်ရှုခြင်းသာဖြစ်ပြီး ငွေလွှဲအမှန်တကယ်အောင်မြင်ကြောင်း သီးခြားအတည်မပြုရသေးပါ။",
        ]
    )
    return "\n".join(lines)
