"""General user command handlers: /help, /scan, /history, /stats, /about."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from config import Settings
from database.db import Database


async def _is_authorized(user_id: int, settings: Settings, db: Database) -> bool:
    if user_id in settings.admin_user_ids:
        return True
    if user_id in settings.authorized_user_ids:
        return True
    return await db.is_user_authorized(user_id)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message:
        return

    text = (
        "📖 အသုံးပြုနည်း လမ်းညွှန် (Help)\n\n"
        "1️⃣ KBZPay, WavePay, AYA Pay, CB Pay စသည့် receipt ပုံကို ပို့ပေးပါ။\n"
        "2️⃣ JPG, JPEG, PNG photo သို့မဟုတ် image document များ လက်ခံပါသည်။\n"
        "3️⃣ Private chat နှင့် Telegram group နှစ်မျိုးလုံးတွင် အသုံးပြုနိုင်ပါသည်။\n"
        "4️⃣ Bot သည် OCR + AI ဖြင့် Provider, Amount, Date, Sender, Receiver, Transaction ID ကို ထုတ်ယူပေးပါမည်။\n"
        "5️⃣ တူညီသော Transaction ID ထပ်မံတွေ့ရှိပါက Duplicate Warning ပြပေးပါမည်။\n\n"
        "📌 Available Commands:\n"
        "/start - Bot စတင်ရန်\n"
        "/help - အသုံးပြုနည်း\n"
        "/scan - ပုံစကင်န်ဖတ်ခြင်း အကြောင်း\n"
        "/history - ခွင့်ပြုထားသော စကင်န်မှတ်တမ်း\n"
        "/stats - စကင်န်စာရင်းဇယား\n"
        "/about - Bot အကြောင်း\n\n"
        "🔒 Security Note: ပုံများကို စစ်ဆေးပြီးသည်နှင့် ယာယီဖိုင်များကို အလိုအလျောက် ဖျက်ပစ်ပါသည်။"
    )
    await message.reply_text(text)


async def scan_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message:
        return

    settings: Settings = context.bot_data["settings"]
    text = (
        "🔍 Receipt Image Scanning အကြောင်း\n\n"
        "ပို့နိုင်သော ပုံအမျိုးအစားများ:\n"
        "• JPG, JPEG, PNG\n"
        "• Photo သို့မဟုတ် Image Document\n"
        f"• အများဆုံး ဖိုင်အရွယ်အစား: {settings.max_image_size_mb:.0f} MB\n\n"
        "ပံ့ပိုးသော Payment Providers:\n"
        "• KBZPay (KPay)\n"
        "• WavePay\n"
        "• AYA Pay\n"
        "• CB Pay\n"
        "• အခြား Myanmar payment receipts\n\n"
        "💡 ပိုမိုတိကျစေရန်:\n"
        "• ကြည်လင်ပြတ်သားသော screenshot ကို ပို့ပါ။\n"
        "• Amount, Date, Transaction ID အကွက်များ မဖြတ်တောက်မိစေရန် ဂရုပြုပါ။\n"
        "• ဖုန်းနံပါတ်/အကောင့်နံပါတ်များကို လုံခြုံရေးအရ အလိုအလျောက် mask လုပ်ပေးပါမည်။\n\n"
        "⚠️ OCR Reading သည် Payment Verification မဟုတ်ပါ။"
    )
    await message.reply_text(text)


async def history_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    if not message or not user:
        return

    settings: Settings = context.bot_data["settings"]
    db: Database = context.bot_data["db"]

    if not await _is_authorized(user.id, settings, db):
        await message.reply_text(
            "⛔ ခွင့်ပြုချက်မရှိပါ။ /history ကို ကြည့်ရှုရန် Admin ထံမှ authorization တောင်းခံပေးပါ။"
        )
        return

    show_all = bool(
        context.args and context.args[0].lower() == "all" and user.id in settings.admin_user_ids
    )
    records = await (db.get_all_history(limit=15) if show_all else db.get_user_history(user.id, limit=10))

    if not records:
        await message.reply_text("📭 စကင်န်မှတ်တမ်း မရှိသေးပါ။")
        return

    title = "🗂 Recent System Scan History (Admin)" if show_all else "🗂 Your Recent Scan History"
    lines = [title, ""]
    for rec in records:
        amt = f"{rec.amount} {rec.currency or ''}".strip() if rec.amount else "N/A"
        dup_badge = " [DUPLICATE]" if rec.is_duplicate else ""
        blur_badge = " [BLURRY]" if rec.is_blurry else ""
        lines.append(
            f"• #{rec.id} | {rec.provider or 'Unknown'} | {amt} | "
            f"ID: {rec.transaction_id or 'N/A'}{dup_badge}{blur_badge}\n"
            f"  📅 {rec.created_at} | ⚠️ {rec.verification_status}"
        )

    lines.append("\nမှတ်ချက်: မှတ်တမ်းအားလုံးသည် OCR reading များသာဖြစ်ပြီး ငွေလွှဲအတည်ပြုပြီး မဟုတ်ပါ။")
    await message.reply_text("\n".join(lines))


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    if not message or not user:
        return

    db: Database = context.bot_data["db"]
    stats = await db.get_stats(user_id=user.id)

    lines = [
        "📊 Your Scanning Statistics",
        "",
        f"🧾 Total Scans: {stats['total_scans']}",
        f"⚠️ Duplicate Warnings: {stats['duplicate_scans']}",
        f"🔎 Blurry Images: {stats['blurry_scans']}",
    ]
    if stats["by_provider"]:
        lines.append("\n🏦 By Provider:")
        for provider, cnt in stats["by_provider"]:
            lines.append(f"• {provider}: {cnt}")

    await message.reply_text("\n".join(lines))


async def about_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message:
        return

    settings: Settings = context.bot_data["settings"]
    ai_status = f"Enabled ({settings.ai_provider})" if settings.ai_api_key and settings.ai_provider != "none" else "OCR-only mode"

    text = (
        f"ℹ️ {settings.bot_name}\n\n"
        "⚙️ Technology Stack:\n"
        "• Python 3.11+ & python-telegram-bot (Async)\n"
        "• Tesseract OCR (Myanmar Unicode + English)\n"
        "• OpenCV & Pillow image preprocessing\n"
        f"• AI Vision Analysis: {ai_status}\n"
        "• SQLite duplicate detection database\n\n"
        "🔒 Privacy & Security:\n"
        "• API keys များကို environment variables (.env) တွင်သာ သိမ်းဆည်းပါသည်။\n"
        "• ယာယီပုံဖိုင်များကို စကင်န်ဖတ်ပြီးနောက် ချက်ချင်းဖျက်ပစ်ပါသည်။\n"
        "• Sensitive account/phone numbers များကို mask ပြုလုပ်ပါသည်။\n\n"
        "⚠️ Disclaimer: ဤ Bot သည် receipt OCR reading tool သာဖြစ်ပြီး "
        "ငွေပေးချေမှု အစစ်အမှန်ဟုတ်/မဟုတ်ကို သီးခြားဘဏ်စနစ်ဖြင့် အတည်ပြုရန် လိုအပ်ပါသည်။"
    )
    await message.reply_text(text)
