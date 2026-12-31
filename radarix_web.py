import os, sys, time, json, types, yaml, re, hmac, threading, queue
from pathlib import Path
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.chdir(Path(__file__).resolve().parent)
os.environ.setdefault("MPLBACKEND", "Agg")
path = ".github/workflows/radarix-coin-query-preview.yml"
with open(path, encoding="utf-8") as f:
    spec = yaml.safe_load(f)
src = next(s["run"] for s in spec["jobs"]["query"]["steps"]
           if s.get("name") == "Coin sorgu dinleyicisi").splitlines()
q = types.ModuleType("radarix_query")
sys.modules[q.__name__] = q
exec(compile("\n".join(src[1:-1]), path, "exec"), q.__dict__)

secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
enabled = os.getenv("RADARIX_ENABLE_WEBHOOK") == "1"
ready = bool(q.TOKEN and q.CHAT and re.fullmatch(r"[A-Za-z0-9_-]{32,256}", secret))
jobs = queue.Queue(maxsize=4)
seen = deque(maxlen=1024)
lock = threading.Lock()

def worker():
    while True:
        msg = jobs.get()
        try:
            s = q.symbol(msg)
            if not s:
                q.say(q.HELP)
            elif q.fast.STOP.is_set():
                q.say("Veri güvenlik sınırı: analiz durduruldu.")
            else:
                q.report(s)
        except (Exception, SystemExit):
            print("Coin sorgusu tamamlanamadı.", flush=True)
            try:
                q.say("Güncel veri veya gönderim doğrulanamadı. Sinyal üretilmedi.")
            except (Exception, SystemExit):
                pass
        finally:
            jobs.task_done()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/health"):
            self.reply(200, b"RADARIX TEST OK")
        else:
            self.reply(404)

    def do_POST(self):
        if self.path != "/telegram":
            return self.reply(404)
        if not enabled or not ready:
            return self.reply(503)
        header = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(header.encode(), secret.encode()):
            return self.reply(403)
        try:
            self.connection.settimeout(10)
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 65536:
                return self.reply(400)
            u = json.loads(self.rfile.read(n))
            m = u["message"]
            chat = m["chat"]
            uid, msg = u["update_id"], m["text"]
            age = time.time() - m["date"]
            if (chat["type"] != "private" or str(chat["id"]) != q.CHAT
                or not isinstance(uid, int) or not isinstance(msg, str)
                or len(msg) > 100 or not -30 <= age <= 300):
                return self.reply(200)
        except (KeyError, TypeError, ValueError, OSError):
            return self.reply(200)
        with lock:
            if uid in seen:
                return self.reply(200)
            try:
                jobs.put_nowait(msg)
            except queue.Full:
                return self.reply(503)
            seen.append(uid)
        self.reply(200)

def register():
    if not enabled or not ready:
        print("Webhook kapalı veya gizli ayarlar eksik.", flush=True)
        return
    base = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9-]+\.onrender\.com", base):
        print("Render adresi doğrulanamadı.", flush=True)
        return
    url = base + "/telegram"
    try:
        old = q.api("getWebhookInfo").get("url", "")
        if old and old != url:
            print("Başka webhook aktif; değiştirilmedi.", flush=True)
            return
        if q.api("setWebhook", url=url, secret_token=secret,
                 allowed_updates=["message"], max_connections=1,
                 drop_pending_updates=False) is not True:
            raise RuntimeError()
        print("Radarix webhook hazır.", flush=True)
    except (Exception, SystemExit):
        print("Webhook kurulamadı.", flush=True)

if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), Handler)
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=register, daemon=True).start()
    print("Radarix test sunucusu hazır.", flush=True)
    server.serve_forever()
