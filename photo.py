"""Photo and image document handler for receipt scanning."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Optional

from telegram import Update
from telegram.ext import ContextTypes

from config import Settings
from database.db import Database
from services.ai_analyzer import AIVisionAnalyzer
from services.ocr import OCRService
from services.receipt_parser import ReceiptParser, format_burmese_receipt_reply
from utils.image_processor import ImageProcessor
from utils.validators import sanitize_log_text, validate_image_file, validate_image_metadata

logger = logging.getLogger(__name__)


async def _can_scan(user_id: int, settings: Settings, db: Database) -> bool:
    if user_id in settings.admin_user_ids:
        return True
    if settings.allow_all_users:
        return True
    if user_id in settings.authorized_user_ids:
        return True
    return await db.is_user_authorized(user_id)


async def handle_receipt_image(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Download, validate, preprocess, OCR + AI analyze, check duplicates, and reply."""
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat
    if not message or not user or not chat:
        return

    settings: Settings = context.bot_data["settings"]
    db: Database = context.bot_data["db"]
    ocr_service: OCRService = context.bot_data["ocr"]
    ai_analyzer: AIVisionAnalyzer = context.bot_data["ai_analyzer"]
    parser: ReceiptParser = context.bot_data["parser"]
    image_processor: ImageProcessor = context.bot_data["image_processor"]

    # Check if scanning is globally enabled by admin
    if not await db.is_scanning_enabled() and user.id not in settings.admin_user_ids:
        await message.reply_text("⏸️ လက်ရှိတွင် Receipt Scanning ကို Admin မှ ယာယီပိတ်ထားပါသည်။")
        return

    # Check access permissions
    if not await _can_scan(user.id, settings, db):
        await message.reply_text(
            "⛔ ခွင့်ပြုချက်မရှိပါ။ ဤ Bot ကို အသုံးပြုရန် Admin ထံမှ ခွင့်ပြုချက် တောင်းခံပေးပါ။"
        )
        return

    # Identify photo vs image document
    tg_file_id: Optional[str] = None
    file_name: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    suffix = ".jpg"

    if message.photo:
        photo = message.photo[-1]  # highest resolution
        tg_file_id = photo.file_id
        file_size = photo.file_size
        mime_type = "image/jpeg"
        suffix = ".jpg"
    elif message.document:
        doc = message.document
        tg_file_id = doc.file_id
        file_name = doc.file_name
        mime_type = doc.mime_type
        file_size = doc.file_size
        suffix = Path(file_name).suffix.lower() if file_name else ".jpg"
    else:
        return

    ok, err_msg = validate_image_metadata(file_name, mime_type, file_size, settings.max_image_size_bytes)
    if not ok:
        await message.reply_text(f"⚠️ {err_msg}")
        return

    loading_msg = await message.reply_text("⏳ Receipt ပုံကို စစ်ဆေးဖတ်ရှုနေပါသည်... ခေတ္တစောင့်ပါ။")

    settings.ensure_directories()
    token = uuid.uuid4().hex
    raw_path = settings.temp_dir / f"{token}{suffix or '.jpg'}"
    processed_path = settings.temp_dir / f"{token}_ocr.png"

    try:
        tg_file = await context.bot.get_file(tg_file_id)
        await tg_file.download_to_drive(custom_path=str(raw_path))

        valid_file, file_err = validate_image_file(raw_path, settings.max_image_size_bytes)
        if not valid_file:
            await loading_msg.edit_text(f"⚠️ {file_err}")
            return

        processed = image_processor.preprocess_for_ocr(raw_path, processed_path)
        ocr_text = await ocr_service.extract_text(processed.ocr_image_path)

        ai_data = await ai_analyzer.analyze_receipt(
            image_path=raw_path,
            ocr_text=ocr_text,
            is_blurry=processed.is_blurry,
        )

        receipt = parser.merge_ai_and_ocr(
            ai_data=ai_data,
            ocr_text=ocr_text,
            is_blurry=processed.is_blurry,
            blur_score=processed.blur_score,
        )

        # Duplicate detection BEFORE saving current scan
        tx_norm = receipt.normalized_tx_id()
        is_dup, first_seen, count = await db.check_duplicate(tx_norm)
        receipt.is_duplicate = is_dup
        receipt.duplicate_first_seen = first_seen
        receipt.duplicate_count = count

        await db.save_scan(
            user_id=user.id,
            chat_id=chat.id,
            username=user.username,
            receipt=receipt,
        )

        reply_text = format_burmese_receipt_reply(receipt)
        await loading_msg.edit_text(reply_text)
    except Exception as exc:
        safe_err = sanitize_log_text(
            str(exc),
            secrets=(settings.telegram_bot_token, settings.ai_api_key),
        )
        logger.exception("Error processing receipt image: %s", safe_err)
        await loading_msg.edit_text(
            "❌ ပုံကို ဖတ်ရှုစဉ် အမှားအယွင်းဖြစ်ပွားပါသည်။ ပိုမိုကြည်လင်သော JPG/PNG ပုံဖြင့် ထပ်မံကြိုးစားပေးပါ။"
        )
    finally:
        # Always delete temporary images after processing
        for tmp_path in (raw_path, processed_path):
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError as cleanup_err:
                logger.warning("Failed to delete temp file %s: %s", tmp_path.name, cleanup_err)
