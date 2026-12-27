import hashlib
import hmac
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, urlparse

import telebot
from telebot import apihelper
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

BASE = os.environ.get("BOT_API_BASE", "https://mechagram.dev").rstrip("/")
apihelper.API_URL = BASE + "/bot{0}/{1}"
apihelper.FILE_URL = BASE + "/file/bot{0}/{1}"

bot = telebot.TeleBot(os.environ["BOT_TOKEN"])
WEBAPP_URL = os.environ["WEBAPP_URL"]


@bot.message_handler(commands=["start"])
def start(message):
    menu = InlineKeyboardMarkup()
    menu.add(InlineKeyboardButton("🚀 Открыть", web_app=WebAppInfo(WEBAPP_URL)))
    bot.send_message(
        message.chat.id,
        "🌌 Gelaxy Drop\n\nОткрывай кейсы, делай апгрейды и играй!",
        reply_markup=menu,
    )


ADMIN_ID = os.environ.get("ADMIN_ID", "")
# владельцы по юзернейму, через запятую, без @
OWNERS = {x.strip().lstrip("@").lower() for x in os.environ.get("ADMIN_USERNAME", "").split(",") if x.strip()}
DB_FILE = "data.json"
lock = threading.Lock()
try:
    with open(DB_FILE, encoding="utf-8") as f:
        db = json.load(f)
except (OSError, ValueError):
    db = {"promos": {}, "full": 0, "bal": 0, "users": {}}


def save_db():
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(db, f)


@bot.message_handler(commands=["id"])
def my_id(message):
    bot.send_message(message.chat.id, f"Ваш ID: {message.from_user.id}\nID этого чата: {message.chat.id}")


def log(who, text):
    stamp = time.strftime("%d.%m %H:%M", time.gmtime(time.time() + 5 * 3600))
    db.setdefault("log", []).append(f"{stamp} {who}: {str(text)[:80]}")
    del db["log"][:-200]


def line(p):
    return f"@{p['name']}: {p['bal']} ⭐, предметов {p['items']} на {p['value']} ⭐"


LOG_CHAT_ID = os.environ.get("LOG_CHAT_ID", "")
DROP_MIN = int(os.environ.get("DROP_MIN", "0"))  # присылать дропы не дешевле этой цены


def announce(text):
    try:
        bot.send_message(LOG_CHAT_ID, text)
    except Exception as e:
        print("Не удалось отправить в чат:", type(e).__name__)


def check_user(init_data):
    """Проверяет подпись initData и возвращает пользователя или None."""
    try:
        data = dict(parse_qsl(init_data, keep_blank_values=True))
        received = data.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", os.environ["BOT_TOKEN"].encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, received):
            return None
        if time.time() - int(data["auth_date"]) > 86400:
            return None
        return json.loads(data["user"])
    except (KeyError, ValueError, TypeError):
        return None


def handle(path, body):
    user = check_user(body.get("initData", ""))
    if not user:
        return {"ok": False, "error": "Откройте приложение заново через бота"}
    uid = str(user["id"])
    who = (user.get("username") or uid).lower()
    owner = uid == ADMIN_ID or who in OWNERS
    admins = db.setdefault("admins", [])
    admin = owner or who in admins
    players = db.setdefault("players", {})

    if path == "/api/state":
        players[uid] = {"name": who, "bal": int(body.get("bal", 0)),
                        "items": int(body.get("items", 0)), "value": int(body.get("value", 0))}
        for text in list(body.get("log", []))[:20]:
            log("@" + who, text)
        lines = []
        for drop in list(body.get("drops", []))[:10]:
            name, price = str(drop[0])[:40], int(drop[1])
            if price >= DROP_MIN:
                lines.append(f"🎁 {name} — {price} ⭐")
        if lines and LOG_CHAT_ID:
            text = f"@{who} выбил:\n" + "\n".join(lines)
            threading.Thread(target=announce, args=(text,), daemon=True).start()
        save_db()
        return {"ok": True}

    if path == "/api/me":
        return {"ok": True, "admin": admin}

    if path == "/api/promo":
        p = db["promos"].get(str(body.get("code", "")))
        if not p:
            return {"ok": False, "error": "Нет такого промокода"}
        if uid in p["used"]:
            return {"ok": False, "error": "Вы уже активировали этот код"}
        if len(p["used"]) >= p["uses"]:
            return {"ok": False, "error": "Активации закончились"}
        p["used"].append(uid)
        log("@" + who, f"активировал {body['code']} (+{p['amount']})")
        save_db()
        return {"ok": True, "amount": p["amount"]}

    if not admin:
        return {"ok": False, "error": "Только для админа"}

    if path in ("/api/admin/addadmin", "/api/admin/deladmin"):
        if not owner:
            return {"ok": False, "error": "Это может только владелец"}
        name = str(body.get("username", "")).strip().lstrip("@").lower()
        if not name:
            return {"ok": False, "error": "Введите юзернейм"}
        if name in admins:
            admins.remove(name)
        if path.endswith("addadmin"):
            admins.append(name)
        log("Админ", f"{'добавил' if path.endswith('addadmin') else 'убрал'} админа @{name}")
        save_db()
        return {"ok": True, "text": "Админы: " + (", ".join("@" + a for a in admins) or "нет")}

    if path == "/api/admin/players":
        top = sorted(players.values(), key=lambda p: -p["bal"])
        text = "\n".join(line(p) for p in top[:50])
        return {"ok": True, "text": f"Игроков: {len(top)}\n{text}"}

    if path == "/api/admin/player":
        name = str(body.get("username", "")).lower()
        found = [line(p) for p in players.values() if p["name"] == name]
        return {"ok": True, "text": "\n".join(found) or "Игрок ещё не заходил"}

    if path == "/api/admin/promos":
        text = "\n".join(
            f"{c}: {p['amount']} ⭐, осталось {p['uses'] - len(p['used'])} из {p['uses']}"
            for c, p in db["promos"].items())
        return {"ok": True, "text": text or "Промокодов нет"}

    if path == "/api/admin/delpromo":
        if not db["promos"].pop(str(body.get("code", "")), None):
            return {"ok": False, "error": "Нет такого промокода"}
        log("Админ", f"удалил промо {body['code']}")
        save_db()
        return {"ok": True, "text": "Промокод удалён"}

    if path == "/api/admin/log":
        return {"ok": True, "text": "\n".join(db.get("log", [])[:-41:-1]) or "Пока пусто"}

    if path == "/api/admin/promo":
        code = str(body.get("code", "")).strip().upper()
        amount, uses = int(body.get("amount", 0)), int(body.get("uses", 0))
        if not code or amount < 1 or uses < 1:
            return {"ok": False, "error": "Заполните название, сумму и активации"}
        if code in db["promos"]:
            return {"ok": False, "error": "Такой код уже есть"}
        db["promos"][code] = {"amount": amount, "uses": uses, "used": []}
        log("Админ", f"создал промо {code}")
        save_db()
        return {"ok": True}

    if path == "/api/admin/reset":
        now = int(time.time())
        log("Админ", f"обнуление {body.get('mode')} {body.get('username') or 'всем'}")
        name = str(body.get("username") or "").lower()
        key = "full" if body.get("mode") == "all" else "bal"
        if name:
            db["users"][name] = now
        else:
            db[key] = now
        save_db()
        return {"ok": True}

    return {"ok": False, "error": "Неизвестный запрос"}


class Api(BaseHTTPRequestHandler):
    def reply(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_OPTIONS(self):
        self.reply({})

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/epoch":
            name = parse_qs(url.query).get("u", [""])[0].lower()
            with lock:
                full = max(db["full"], db["users"].get(name, 0))
                self.reply({"full": full, "bal": db["bal"]})
        else:
            self.reply({"ok": True})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if size > 10000:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            with lock:
                result = handle(self.path, body)
        except (ValueError, TypeError, AttributeError):
            result = {"ok": False, "error": "Неверный запрос"}
        self.reply(result)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    server = ThreadingHTTPServer(("0.0.0.0", port), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    bot.infinity_polling()
