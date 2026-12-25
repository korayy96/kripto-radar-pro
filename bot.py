
import os
import requests

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

def send_message(message):
    if not TOKEN or not CHAT_ID:
        print("Telegram bilgileri eksik.")
        return

    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={"chat_id": CHAT_ID, "text": message},
        timeout=15
    )
    response.raise_for_status()

def scan_market():
    url = "https://api.binance.com/api/v3/ticker/24hr"
    response = requests.get(url, timeout=20)
    response.raise_for_status()

    candidates = []

    for coin in response.json():
        if not coin["symbol"].endswith("USDT"):
            continue

        volume = float(coin["quoteVolume"])
        change = float(coin["priceChangePercent"])

        if volume >= 1_000_000 and -3 <= change <= 5:
            candidates.append((coin["symbol"], volume, change))

    candidates.sort(key=lambda x: x[1], reverse=True)
    return candidates[:10]

if __name__ == "__main__":
    coins = scan_market()
    message = "KRIPTO RADAR PRO\n\n"

    for symbol, volume, change in coins:
        message += f"{symbol}: %{change:.2f}\n"

    print(message)
    if TOKEN and CHAT_ID:
        send_message(message)
