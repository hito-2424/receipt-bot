"""/start command handler."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from config import Settings


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Greet user in Burmese and English with quick instructions."""
    message = update.effective_message
    if not message:
        return

    settings: Settings = context.bot_data["settings"]
    user = update.effective_user
    display_name = user.first_name if user and user.first_name else "User"

    text = (
        f"👋 မင်္ဂလာပါ {display_name}!\n"
        f"🤖 {settings.bot_name} မှ ကြိုဆိုပါတယ်။\n\n"
        "ဤ Bot သည် KBZPay, WavePay, AYA Pay, CB Pay နှင့် အခြား Myanmar payment receipt ပုံများကို "
        "Tesseract OCR + AI Vision ဖြင့် ဖတ်ရှု၍ စနစ်တကျ ခွဲခြမ်းပြသပေးပါသည်။\n\n"
        "📤 အသုံးပြုရန်: Payment receipt ပုံ (JPG / JPEG / PNG) သို့မဟုတ် image document ကို တိုက်ရိုက်ပို့လိုက်ပါ။\n\n"
        "📌 Commands:\n"
        "/help - အသုံးပြုနည်း\n"
        "/scan - ပုံစကင်န်ဖတ်နည်း အသေးစိတ်\n"
        "/history - မိမိ၏ စကင်န်မှတ်တမ်း\n"
        "/stats - စကင်န်စာရင်းဇယား\n"
        "/about - Bot အကြောင်း\n\n"
        "⚠️ သတိပြုရန်: OCR ဖတ်ရှုပြီးစီးခြင်းသည် ငွေလွှဲအမှန်တကယ်အောင်မြင်ကြောင်း အတည်ပြုခြင်း မဟုတ်ပါ။"
    )
    await message.reply_text(text)
