

import os
import requests

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

if not TOKEN or not CHAT_ID:
    raise SystemExit("Telegram ayarlari eksik.")

url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

response = requests.post(
    url,
    json={
        "chat_id": CHAT_ID,
        "text": "Kripto Radar Pro: Test mesaji basarili!"
    },
    timeout=20
)

response.raise_for_status()
print("Telegram test mesaji gonderildi.")
