# KPay AI Receipt Scanner Bot

A modular, async Telegram bot built with **Python 3.11+**, **python-telegram-bot**, **Tesseract OCR (Myanmar + English)**, **OpenCV**, **Pillow**, **AI Vision API (Claude or OpenAI-compatible)**, and **SQLite**.

It reads payment receipt images (KBZPay, WavePay, AYA Pay, CB Pay, and other Myanmar receipts), detects duplicate Transaction IDs, warns on blurry/missing fields, masks sensitive numbers, and replies in clean Burmese.

> **Important Security Notice:** OCR reading completion does **not** verify that a payment succeeded or that a screenshot is genuine. Always verify independently in your banking app or merchant portal.

---

## Project Structure

```
kpay-ai-receipt-bot/
├── bot.py
├── config.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── handlers/
│   ├── __init__.py
│   ├── start.py
│   ├── photo.py
│   ├── commands.py
│   └── admin.py
├── services/
│   ├── __init__.py
│   ├── ocr.py
│   ├── ai_analyzer.py
│   └── receipt_parser.py
├── database/
│   ├── __init__.py
│   ├── db.py
│   └── models.py
├── utils/
│   ├── __init__.py
│   ├── image_processor.py
│   └── validators.py
└── tests/
    └── test_bot.py
```

---

## 1. Linux Cloud Hosting Setup (Ubuntu / Debian)

Update packages and install Python 3.11+, Tesseract OCR with Myanmar & English language packs, and OpenCV runtime libraries:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip \
  tesseract-ocr tesseract-ocr-eng tesseract-ocr-mya \
  libgl1 libglib2.0-0
```

Verify Tesseract Myanmar language pack:

```bash
tesseract --list-langs
# Expected to include: eng, mya
```

---

## 2. Python Environment & Installation

```bash
cd kpay-ai-receipt-bot
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

---

## 3. Environment Configuration

Copy `.env.example` to `.env` and fill in your credentials:

```bash
cp .env.example .env
nano .env
```

Required variables:
- `TELEGRAM_BOT_TOKEN` — Token from `@BotFather`
- `AI_PROVIDER` — `claude`, `openai`, or `none` (OCR-only fallback)
- `AI_API_KEY` — Your Claude (Anthropic) or OpenAI-compatible API key
- `AI_MODEL` — e.g., `claude-3-5-sonnet-20241022` or `gpt-4o-mini`
- `ADMIN_USER_IDS` — Comma-separated Telegram numeric user IDs for admins
- `AUTHORIZED_USER_IDS` — Comma-separated Telegram numeric user IDs allowed to view `/history`

Never commit `.env` to Git.

---

## 4. Run the Bot

```bash
source .venv/bin/activate
python3 bot.py
```

### Run Unit Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## 5. Production Deployment with `systemd` (Auto-Restart & Logging)

Create `/etc/systemd/system/kpay-receipt-bot.service`:

```ini
[Unit]
Description=KPay AI Receipt Scanner Telegram Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/opt/kpay-ai-receipt-bot
EnvironmentFile=/opt/kpay-ai-receipt-bot/.env
ExecStart=/opt/kpay-ai-receipt-bot/.venv/bin/python /opt/kpay-ai-receipt-bot/bot.py
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now kpay-receipt-bot
sudo systemctl status kpay-receipt-bot
```

View live logs:

```bash
sudo journalctl -u kpay-receipt-bot -f
```

---

## 6. Bot Commands

### User Commands
- `/start` — Welcome message & quick guide
- `/help` — Full usage instructions
- `/scan` — Supported image types & tips
- `/history` — Authorized user's recent scan history
- `/stats` — Personal scanning statistics
- `/about` — Tech stack & security disclaimer

### Admin Commands (Restricted to `ADMIN_USER_IDS`)
- `/admin` — Admin control panel & active settings
- `/admin_stats` — System-wide scan statistics
- `/enable_scan` — Enable receipt scanning
- `/disable_scan` — Pause receipt scanning
- `/add_user <user_id> [note]` — Authorize a user for `/history` / scanning
- `/remove_user <user_id>` — Remove authorization
- `/list_users` — List authorized users stored in SQLite
- `/set_setting <key> <value>` — Update bot settings
- `/history all` — View latest system-wide scans
