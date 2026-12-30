"""Admin-only command handlers for configuration, user access, and stats."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from config import Settings
from database.db import Database


def is_admin(user_id: int, settings: Settings) -> bool:
    """Return True strictly when user_id is in configured ADMIN_USER_IDS."""
    return user_id in settings.admin_user_ids


async def _deny_if_not_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    message = update.effective_message
    user = update.effective_user
    settings: Settings = context.bot_data["settings"]
    if not message or not user:
        return True
    if not is_admin(user.id, settings):
        await message.reply_text("⛔ Unauthorized: ဤ command ကို Admin များသာ အသုံးပြုခွင့်ရှိပါသည်။")
        return True
    return False


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _deny_if_not_admin(update, context):
        return
    message = update.effective_message
    db: Database = context.bot_data["db"]
    all_settings = await db.get_all_settings()
    settings_lines = "\n".join(f"• {k} = {v}" for k, v in all_settings.items()) or "• (none)"

    text = (
        "🛠 Admin Control Panel\n\n"
        "Current Settings:\n"
        f"{settings_lines}\n\n"
        "Admin Commands:\n"
        "/admin_stats - စနစ်တစ်ခုလုံး၏ စာရင်းဇယား\n"
        "/enable_scan - Receipt scanning ဖွင့်ရန်\n"
        "/disable_scan - Receipt scanning ပိတ်ရန်\n"
        "/add_user <user_id> [note] - Authorized user ထည့်ရန်\n"
        "/remove_user <user_id> - Authorized user ဖယ်ရှားရန်\n"
        "/list_users - Authorized users စာရင်းကြည့်ရန်\n"
        "/set_setting <key> <value> - Bot setting ပြင်ဆင်ရန်\n"
        "/history all - စနစ်တစ်ခုလုံး၏ နောက်ဆုံး scan မှတ်တမ်းများ"
    )
    await message.reply_text(text)


async def admin_stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _deny_if_not_admin(update, context):
        return
    message = update.effective_message
    db: Database = context.bot_data["db"]
    stats = await db.get_stats(user_id=None)
    scan_enabled = await db.is_scanning_enabled()

    lines = [
        "📈 System-Wide Admin Statistics",
        "",
        f"🔘 Scanning Status: {'ENABLED' if scan_enabled else 'DISABLED'}",
        f"🧾 Total Scans: {stats['total_scans']}",
        f"👥 Unique Users: {stats['unique_users']}",
        f"⚠️ Duplicate Warnings: {stats['duplicate_scans']}",
        f"🔎 Blurry Images: {stats['blurry_scans']}",
    ]
    if stats["by_provider"]:
        lines.append("\n🏦 Top Providers:")
        for provider, cnt in stats["by_provider"]:
            lines.append(f"• {provider}: {cnt}")

    await message.reply_text("\n".join(lines))


async def enable_scan_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _deny_if_not_admin(update, context):
        return
    db: Database = context.bot_data["db"]
    await db.set_setting("scanning_enabled", "true")
    await update.effective_message.reply_text("✅ Receipt image scanning ကို ပြန်လည်ဖွင့်လိုက်ပါပြီ။")


async def disable_scan_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _deny_if_not_admin(update, context):
        return
    db: Database = context.bot_data["db"]
    await db.set_setting("scanning_enabled", "false")
    await update.effective_message.reply_text("⏸️ Receipt image scanning ကို ယာယီပိတ်လိုက်ပါပြီ။")


async def add_user_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _deny_if_not_admin(update, context):
        return
    message = update.effective_message
    if not context.args or not context.args[0].lstrip("-").isdigit():
        await message.reply_text("အသုံးပြုပုံ: /add_user <telegram_user_id> [optional_note]")
        return

    target_id = int(context.args[0])
    note = " ".join(context.args[1:]) if len(context.args) > 1 else ""
    db: Database = context.bot_data["db"]
    await db.add_authorized_user(target_id, added_by=update.effective_user.id, note=note)
    await message.reply_text(f"✅ User ID `{target_id}` ကို authorized list သို့ ထည့်ပြီးပါပြီ।")


async def remove_user_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _deny_if_not_admin(update, context):
        return
    message = update.effective_message
    if not context.args or not context.args[0].lstrip("-").isdigit():
        await message.reply_text("အသုံးပြုပုံ: /remove_user <telegram_user_id>")
        return

    target_id = int(context.args[0])
    db: Database = context.bot_data["db"]
    removed = await db.remove_authorized_user(target_id)
    if removed:
        await message.reply_text(f"🗑️ User ID {target_id} ကို authorized list မှ ဖယ်ရှားပြီးပါပြီ။")
    else:
        await message.reply_text(f"ℹ️ User ID {target_id} သည် authorized list ထဲတွင် မရှိပါ။")


async def list_users_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _deny_if_not_admin(update, context):
        return
    db: Database = context.bot_data["db"]
    users = await db.list_authorized_users()
    if not users:
        await update.effective_message.reply_text("📭 SQLite authorized user list အလွတ်ဖြစ်နေပါသည်။")
        return

    lines = ["👥 Authorized Users", ""]
    for u in users:
        note = f" ({u['note']})" if u.get("note") else ""
        lines.append(f"• {u['user_id']}{note} — added {u['created_at']}")
    await update.effective_message.reply_text("\n".join(lines))


async def set_setting_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _deny_if_not_admin(update, context):
        return
    message = update.effective_message
    allowed_keys = {"scanning_enabled", "default_language", "blur_threshold_note"}
    if not context.args or len(context.args) < 2:
        await message.reply_text(
            f"အသုံးပြုပုံ: /set_setting <key> <value>\nAllowed keys: {', '.join(sorted(allowed_keys))}"
        )
        return

    key = context.args[0].strip().lower()
    value = " ".join(context.args[1:]).strip()
    if key not in allowed_keys:
        await message.reply_text(f"⚠️ Invalid key. Allowed keys: {', '.join(sorted(allowed_keys))}")
        return

    db: Database = context.bot_data["db"]
    await db.set_setting(key, value)
    await message.reply_text(f"✅ Setting updated: {key} = {value}")
