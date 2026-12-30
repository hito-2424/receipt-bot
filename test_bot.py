"""Comprehensive unit and integration tests for KPay AI Receipt Scanner Bot."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import Settings
from database.db import Database
from database.models import ParsedReceipt
from services.ai_analyzer import _extract_json_object
from services.ocr import OCRService
from services.receipt_parser import ReceiptParser, format_burmese_receipt_reply
from utils.image_processor import ImageProcessor
from utils.validators import (
    mask_account_number,
    sanitize_log_text,
    validate_image_file,
    validate_image_metadata,
)


def _create_sample_receipt_image(path: Path, blurry: bool = False) -> None:
    """Create a synthetic KBZPay receipt image for OCR & preprocessing tests."""
    img = Image.new("RGB", (900, 1100), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 38)
        font_md = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 28)
    except OSError:
        font_lg = ImageFont.load_default()
        font_md = ImageFont.load_default()

    lines = [
        ("KBZPay", font_lg),
        ("Transaction Successful", font_md),
        ("Amount: 20,000 Ks", font_lg),
        ("Date: 29/12/2026 14:35:00", font_md),
        ("Transaction ID: 0100394857291038", font_md),
        ("From: Aung Aung 09123456789", font_md),
        ("To: Phyo Htet Wai 09987654321", font_md),
        ("Type: Transfer", font_md),
    ]
    y = 70
    for text, font in lines:
        draw.text((70, y), text, fill=(15, 23, 42), font=font)
        y += 95

    img.save(path, format="PNG")
    if blurry:
        arr = cv2.imread(str(path))
        blurred = cv2.GaussianBlur(arr, (31, 31), 15)
        cv2.imwrite(str(path), blurred)


class TestValidatorsAndMasking(unittest.TestCase):
    def test_mask_account_and_phone_numbers(self) -> None:
        self.assertEqual(mask_account_number("09123456789"), "09*****6789")
        self.assertEqual(mask_account_number("+959123456789"), "+95******6789")
        self.assertEqual(mask_account_number("12345678901234"), "**********1234")
        self.assertIsNone(mask_account_number(None))

    def test_sanitize_log_text_redacts_secrets(self) -> None:
        msg = "Error calling bot with token 123456:ABCDEF_SECRET and phone 09123456789"
        cleaned = sanitize_log_text(msg, secrets=("123456:ABCDEF_SECRET",))
        self.assertNotIn("123456:ABCDEF_SECRET", cleaned)
        self.assertIn("[REDACTED]", cleaned)
        self.assertNotIn("09123456789", cleaned)

    def test_validate_metadata_rejects_bad_types_and_sizes(self) -> None:
        ok, _ = validate_image_metadata("receipt.jpg", "image/jpeg", 1024, 10 * 1024 * 1024)
        self.assertTrue(ok)
        ok, _ = validate_image_metadata("document.pdf", "application/pdf", 1024, 10 * 1024 * 1024)
        self.assertFalse(ok)
        ok, _ = validate_image_metadata("huge.png", "image/png", 20 * 1024 * 1024, 10 * 1024 * 1024)
        self.assertFalse(ok)

    def test_validate_image_file_rejects_corrupt_and_tiny(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "fake.jpg"
            bad.write_bytes(b"not an image at all")
            ok, _ = validate_image_file(bad, 10 * 1024 * 1024)
            self.assertFalse(ok)

            tiny = Path(tmp) / "tiny.png"
            Image.new("RGB", (40, 40), (255, 255, 255)).save(tiny)
            ok, _ = validate_image_file(tiny, 10 * 1024 * 1024)
            self.assertFalse(ok)

            valid = Path(tmp) / "valid.png"
            _create_sample_receipt_image(valid)
            ok, _ = validate_image_file(valid, 10 * 1024 * 1024)
            self.assertTrue(ok)


class TestImageAndOCR(unittest.IsolatedAsyncioTestCase):
    async def test_valid_receipt_preprocessing_and_ocr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "receipt.png"
            dst = Path(tmp) / "receipt_ocr.png"
            _create_sample_receipt_image(src, blurry=False)

            processor = ImageProcessor(blur_threshold=60.0)
            processed = processor.preprocess_for_ocr(src, dst)
            self.assertTrue(processed.ocr_image_path.exists())
            self.assertFalse(processed.is_blurry)

            ocr = OCRService(preferred_languages="mya+eng")
            text = await ocr.extract_text(processed.ocr_image_path)
            self.assertIn("KBZPay", text)
            self.assertIn("20,000", text)

    def test_blurry_image_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "blurry.png"
            dst = Path(tmp) / "blurry_ocr.png"
            _create_sample_receipt_image(src, blurry=True)

            processor = ImageProcessor(blur_threshold=60.0)
            processed = processor.preprocess_for_ocr(src, dst)
            self.assertTrue(processed.is_blurry)
            self.assertLess(processed.blur_score, 60.0)


class TestReceiptParser(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = ReceiptParser()

    def test_english_kpay_parsing_and_formatting(self) -> None:
        sample_ocr = """
        KBZPay
        Transaction Successful
        Amount: 20,000 Ks
        Date: 29/12/2026 14:35:00
        Transaction ID: 0100394857291038
        From: Aung Aung 09123456789
        To: Phyo Htet Wai 09987654321
        Type: Transfer
        """
        receipt = self.parser.parse_from_ocr(sample_ocr)
        self.assertEqual(receipt.provider, "KBZPay")
        self.assertEqual(receipt.amount, "20,000")
        self.assertEqual(receipt.currency, "Ks")
        self.assertEqual(receipt.transaction_id, "0100394857291038")
        self.assertEqual(receipt.receiver_name, "Phyo Htet Wai")
        self.assertEqual(receipt.sender_account_masked, "09*****6789")
        self.assertEqual(receipt.receiver_account_masked, "09*****4321")

        reply = format_burmese_receipt_reply(receipt)
        self.assertIn("🧾 Receipt Scan Result", reply)
        self.assertIn("🏦 Provider: KBZPay", reply)
        self.assertIn("💰 Amount: 20,000 Ks", reply)
        self.assertIn("✅ OCR Reading Completed", reply)
        self.assertIn("OCR completion does not mean payment verification", reply)
        self.assertNotIn("09123456789", reply)

    def test_myanmar_unicode_and_numerals(self) -> None:
        sample_my = """
        ကေဘီဇက်ပေး
        ငွေပမာဏ: ၂၅,၀၀၀ ကျပ်
        ငွေလွှဲအမှတ်: TXN-99887766
        လက်ခံသူ: မောင်မောင်
        ငွေလွှဲပြီးစီးပါပြီ
        """
        receipt = self.parser.parse_from_ocr(sample_my)
        self.assertEqual(receipt.provider, "KBZPay")
        self.assertEqual(receipt.amount, "25,000")
        self.assertEqual(receipt.currency, "Ks")
        self.assertEqual(receipt.transaction_id, "TXN-99887766")
        self.assertEqual(receipt.receiver_name, "မောင်မောင်")
        self.assertEqual(receipt.status_text, "ငွေလွှဲပြီးစီးပါပြီ")

    def test_missing_fields_never_invented(self) -> None:
        receipt = self.parser.parse_from_ocr("WavePay receipt blurry partial text")
        self.assertEqual(receipt.provider, "WavePay")
        self.assertIsNone(receipt.amount)
        self.assertIsNone(receipt.transaction_id)
        self.assertIn("amount", receipt.missing_fields)
        self.assertIn("transaction_id", receipt.missing_fields)

    def test_ai_json_extraction_and_merge(self) -> None:
        raw = '```json\n{"provider":"AYA Pay","amount":"15,000","currency":"MMK","transaction_id":"AYA20261229001","receiver_name":"Su Su","missing_fields":["transaction_date"],"unreadable_fields":[],"explanation_my":"AYA Pay ပြေစာဖြစ်ပါသည်။"}\n```'
        data = _extract_json_object(raw)
        self.assertIsNotNone(data)
        receipt = self.parser.merge_ai_and_ocr(data, ocr_text="")
        self.assertEqual(receipt.provider, "AYA Pay")
        self.assertEqual(receipt.currency, "Ks")
        self.assertEqual(receipt.source_engine, "ai+ocr")
        self.assertIsNone(receipt.transaction_date)
        self.assertIn("transaction_date", receipt.missing_fields)
        self.assertFalse(receipt.to_json_dict()["verified"])


class TestDatabaseAndDuplicates(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_detection_and_unverified_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            await db.initialize(default_scanning_enabled=True, initial_authorized_users=[111])

            r1 = ParsedReceipt(
                provider="KBZPay",
                amount="20,000",
                currency="Ks",
                transaction_id="0100-ABC-12345",
                receiver_name="Phyo Htet Wai",
            )
            dup, first_seen, count = await db.check_duplicate(r1.normalized_tx_id())
            self.assertFalse(dup)
            self.assertEqual(count, 0)
            await db.save_scan(user_id=111, chat_id=111, username="tester", receipt=r1)

            # Second scan with same normalized transaction ID
            r2 = ParsedReceipt(
                provider="KBZPay",
                amount="20,000",
                currency="Ks",
                transaction_id="0100abc12345".replace("0100abc", "0100-ABC-"),
            )
            dup2, first_seen2, count2 = await db.check_duplicate(r2.normalized_tx_id())
            self.assertTrue(dup2)
            self.assertEqual(count2, 1)
            self.assertIsNotNone(first_seen2)
            r2.is_duplicate = dup2
            r2.duplicate_first_seen = first_seen2
            r2.duplicate_count = count2
            await db.save_scan(user_id=111, chat_id=111, username="tester", receipt=r2)

            history = await db.get_user_history(111)
            self.assertEqual(len(history), 2)
            self.assertEqual(history[0].verification_status, "UNVERIFIED_OCR_ONLY")
            self.assertTrue(history[0].is_duplicate)

            stats = await db.get_stats()
            self.assertEqual(stats["total_scans"], 2)
            self.assertEqual(stats["duplicate_scans"], 1)

            # Settings & authorization
            self.assertTrue(await db.is_scanning_enabled())
            await db.set_setting("scanning_enabled", "false")
            self.assertFalse(await db.is_scanning_enabled())
            self.assertTrue(await db.is_user_authorized(111))
            self.assertFalse(await db.is_user_authorized(999))
            await db.add_authorized_user(999, added_by=111, note="staff")
            self.assertTrue(await db.is_user_authorized(999))
            self.assertTrue(await db.remove_authorized_user(999))
            self.assertFalse(await db.is_user_authorized(999))

    def test_admin_authorization_logic(self) -> None:
        cfg = Settings(admin_user_ids=frozenset({10001, 10002}))
        self.assertIn(10001, cfg.admin_user_ids)
        self.assertNotIn(99999, cfg.admin_user_ids)


class TestSyntaxCompilation(unittest.TestCase):
    def test_all_python_modules_compile(self) -> None:
        import py_compile

        for py_file in PROJECT_ROOT.rglob("*.py"):
            py_compile.compile(str(py_file), doraise=True)


if __name__ == "__main__":
    unittest.main()
