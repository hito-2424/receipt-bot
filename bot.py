"""Main entrypoint for KPay AI Receipt Scanner Bot."""

from __future__ import annotations

import logging
import sys

from telegram import BotCommand, Update
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import settings
from database.db import Database
from handlers import (
    about_command,
    add_user_command,
    admin_command,
    admin_stats_command,
    disable_scan_command,
    enable_scan_command,
    handle_receipt_image,
    help_command,
    history_command,
    list_users_command,
    remove_user_command,
    scan_command,
    set_setting_command,
    start_command,
    stats_command,
)
from services.ai_analyzer import AIVisionAnalyzer
from services.ocr import OCRService
from services.receipt_parser import ReceiptParser
from utils.image_processor import ImageProcessor
from utils.validators import sanitize_log_text


def configure_logging() -> None:
    level = getattr(logging, settings.log_level, logging.INFO)
    logging.basicConfig(
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        level=level,
        stream=sys.stdout,
    )
    # Reduce noisy HTTP request logs that could contain bot token in URLs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


async def on_startup(app: Application) -> None:
    db: Database = app.bot_data["db"]
    await db.initialize(
        default_scanning_enabled=settings.scanning_enabled_default,
        initial_authorized_users=list(settings.authorized_user_ids | settings.admin_user_ids),
    )

    commands = [
        BotCommand("start", "Start bot"),
        BotCommand("help", "Show instructions"),
        BotCommand("scan", "Explain image scanning"),
        BotCommand("history", "Show authorized scan history"),
        BotCommand("stats", "Show scanning statistics"),
        BotCommand("about", "About this bot"),
    ]
    await app.bot.set_my_commands(commands)
    logging.getLogger(__name__).info("%s started successfully.", settings.bot_name)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    err_text = sanitize_log_text(
        str(context.error),
        secrets=(settings.telegram_bot_token, settings.ai_api_key),
    )
    logging.getLogger(__name__).error("Unhandled bot error: %s", err_text)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "❌ ယာယီအမှားအယွင်းဖြစ်ပွားပါသည်။ ခဏအကြာတွင် ထပ်မံကြိုးစားပေးပါ။"
            )
        except Exception:
            pass


def build_application() -> Application:
    settings.validate(require_bot_token=True)
    settings.ensure_directories()

    app = ApplicationBuilder().token(settings.telegram_bot_token).post_init(on_startup).build()

    # Shared dependencies
    app.bot_data["settings"] = settings
    app.bot_data["db"] = Database(settings.database_path)
    app.bot_data["ocr"] = OCRService(
        tesseract_cmd=settings.tesseract_cmd,
        preferred_languages=settings.ocr_languages,
    )
    app.bot_data["ai_analyzer"] = AIVisionAnalyzer(
        provider=settings.ai_provider,
        api_key=settings.ai_api_key,
        model=settings.ai_model,
        base_url=settings.ai_base_url,
        timeout_seconds=settings.ai_timeout_seconds,
    )
    app.bot_data["parser"] = ReceiptParser()
    app.bot_data["image_processor"] = ImageProcessor(blur_threshold=settings.blur_threshold)

    # User commands
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("scan", scan_command))
    app.add_handler(CommandHandler("history", history_command))
    app.add_handler(CommandHandler("stats", stats_command))
    app.add_handler(CommandHandler("about", about_command))

    # Admin commands
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CommandHandler("admin_stats", admin_stats_command))
    app.add_handler(CommandHandler("enable_scan", enable_scan_command))
    app.add_handler(CommandHandler("disable_scan", disable_scan_command))
    app.add_handler(CommandHandler("add_user", add_user_command))
    app.add_handler(CommandHandler("remove_user", remove_user_command))
    app.add_handler(CommandHandler("list_users", list_users_command))
    app.add_handler(CommandHandler("set_setting", set_setting_command))

    # Photos and image documents (works in private chats and groups)
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, handle_receipt_image))

    app.add_error_handler(error_handler)
    return app


def main() -> None:
    configure_logging()
    app = build_application()
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
