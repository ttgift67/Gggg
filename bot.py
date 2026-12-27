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


CHAT_ID = os.environ.get("CHAT_ID")
OWNER = "oihelp"  # владелец
ADMINS = {a.strip().lstrip("@").lower() for a in os.environ.get("ADMINS", "").split(",") if a.strip()} | {OWNER}
DB_PATH = os.environ.get("DB_PATH", "db.json")
LOCK = threading.RLock()
try:
    with open(DB_PATH, encoding="utf-8") as f:
        DB = json.load(f)
except FileNotFoundError:
    DB = {"users": {}, "promos": {}, "admins": [], "log": [], "min": 500, "full": 0, "bal": 0}


def save():
    with open(DB_PATH + ".tmp", "w", encoding="utf-8") as f:
        json.dump(DB, f, ensure_ascii=False)
    os.replace(DB_PATH + ".tmp", DB_PATH)


def player(name):
    return DB["users"].setdefault(name, {"id": 0, "bal": 0, "inv": [], "add": 0, "ban": False, "seen": 0, "full": 0, "be": 0})


def log(text):
    DB["log"] = (DB["log"] + [time.strftime("%d.%m %H:%M ") + text])[-200:]


def check_user(init_data):
    if not init_data:
        return "нет данных входа (initData пустой)"
    data = dict(parse_qsl(init_data, keep_blank_values=True))
    sign = data.pop("hash", "")
    text = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    key = hmac.new(b"WebAppData", bot.token.encode(), hashlib.sha256).digest()
    good = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good.encode(), sign.encode()):
        return "подпись не совпала, поля: " + ", ".join(sorted(data))
    if time.time() - int(data.get("auth_date", 0)) > 86400:
        return "вход устарел, откройте приложение заново"
    return json.loads(data["user"])


def broadcast(ids, text):
    for i in ids:
        try:
            bot.send_message(i, text)
        except Exception:
            pass
        time.sleep(0.05)


def admin(cmd, b):
    name = str(b.get("username", "")).strip().lstrip("@").lower()
    users = DB["users"]
    if cmd in ("player", "give", "ban", "unban") and name not in users:
        return "Игрок не найден"
    if cmd == "players":
        return "\n".join(f"@{n}: {u['bal']} ⭐" for n, u in users.items()) or "Пусто"
    if cmd == "player":
        u = users[name]
        items = ", ".join(f"{n} ({p})" for n, p in u["inv"]) or "пусто"
        return f"@{name}: {u['bal']} ⭐{' 🚫 бан' if u['ban'] else ''}\nИнвентарь: {items}"
    if cmd == "give":
        users[name]["add"] += int(b["amount"])
        return "Готово, игрок получит при открытой игре"
    if cmd in ("ban", "unban"):
        users[name]["ban"] = cmd == "ban"
        return "Готово"
    if cmd == "stats":
        day = sum(time.time() - u["seen"] < 86400 for u in users.values())
        top = sorted(users.items(), key=lambda x: -x[1]["bal"])[:10]
        return f"Игроков: {len(users)}\nЗа 24 часа: {day}\nТоп:\n" + "\n".join(f"@{n}: {u['bal']}" for n, u in top)
    if cmd == "promo":
        code, amount, uses = str(b["code"]).strip().upper(), int(b["amount"]), int(b["uses"])
        if not code or amount <= 0 or uses <= 0:
            return "Проверьте поля"
        DB["promos"][code] = {"amount": amount, "uses": uses, "used": []}
        return "Промокод создан"
    if cmd == "promos":
        return "\n".join(f"{c}: {p['amount']} ⭐, {len(p['used'])}/{p['uses']}" for c, p in DB["promos"].items()) or "Нет"
    if cmd == "delpromo":
        return "Удалён" if DB["promos"].pop(b.get("code"), None) else "Не найден"
    if cmd == "log":
        return "\n".join(DB["log"][-30:]) or "Пусто"
    if cmd == "minprize":
        DB["min"] = max(0, int(b["amount"]))
        return "Сообщения выключены" if not DB["min"] else f"Минимум: {DB['min']} ⭐"
    if cmd == "broadcast":
        text = str(b.get("text", "")).strip()[:4000]
        if not text:
            return "Пустой текст"
        ids = [u["id"] for u in users.values() if u["id"]]
        threading.Thread(target=broadcast, args=(ids, text), daemon=True).start()
        return f"Отправляю: {len(ids)}"
    if cmd in ("addadmin", "deladmin") and name:
        DB["admins"] = [a for a in DB["admins"] if a != name] + ([name] if cmd == "addadmin" else [])
        return "Готово (админы из ADMINS не удаляются)"
    if cmd == "reset":
        now, full = int(time.time()), b.get("mode") == "all"
        if name and name not in users:
            return "Игрок не найден"
        target = users[name] if name else DB
        target["full" if full else "be"if name else "bal"] = now
        for u in [users[name]] if name else users.values():
            u.update(bal=0, add=0)
            if full:
                u["inv"] = []
        return "Готово"
    return "Неизвестная команда"


@bot.message_handler(commands=["start"])
def start(message):
    u = message.from_user
    with LOCK:
        player((u.username or str(u.id)).lower())["id"] = u.id
        save()
    menu = InlineKeyboardMarkup()
    menu.add(InlineKeyboardButton("🚀 Открыть", web_app=WebAppInfo(WEBAPP_URL)))
    bot.send_message(
        message.chat.id,
        "🌌 Galaxy Cases\n\nОткрывай кейсы, делай апгрейды и играй!",
        reply_markup=menu,
    )


class Health(BaseHTTPRequestHandler):
    def reply(self, data=None, code=200):
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if data is not None:
            self.wfile.write(json.dumps(data).encode())

    def do_OPTIONS(self):
        self.reply(code=204)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path != "/api/epoch":
            return self.reply({"ok": True})
        name = parse_qs(url.query).get("u", [""])[0]
        u = DB["users"].get(name, {})
        self.reply({"full": max(DB["full"], u.get("full", 0)), "bal": max(DB["bal"], u.get("be", 0))})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 200000:
                return self.reply({"ok": False}, 400)
            b = json.loads(self.rfile.read(size))
            tg = check_user(b.get("initData", ""))
            if isinstance(tg, str):
                print("Вход отклонён:", tg)
                return self.reply({"ok": False, "error": "Вход отклонён: " + tg}, 403)
            with LOCK:
                result, message = self.route(self.path, tg, b)
                save()
            if message and CHAT_ID:
                bot.send_message(CHAT_ID, message)
            self.reply(result)
        except Exception as e:
            print("Ошибка API:", type(e).__name__)
            self.reply({"ok": False, "error": "Ошибка сервера"}, 500)

    def route(self, path, tg, b):
        name = (tg.get("username") or str(tg["id"])).lower()
        u = player(name)
        u.update(id=tg["id"], seen=int(time.time()))
        is_admin = bool(tg.get("username")) and name in ADMINS | set(DB["admins"])
        if path.startswith("/api/admin/"):
            if not is_admin:
                return {"ok": False, "error": "Нет доступа"}, None
            cmd = path.rsplit("/", 1)[1]
            if cmd in ("addadmin", "deladmin") and name != OWNER:
                return {"ok": True, "text": "Это может только владелец"}, None
            text = admin(cmd, b)
            if cmd not in ("players", "player", "stats", "promos", "log"):
                log(f"админ @{name}: {cmd}")
            return {"ok": True, "text": text}, None
        if path == "/api/me":
            return {"ok": True, "admin": is_admin}, None
        if u["ban"]:
            return {"ok": False, "banned": True, "error": "Вы заблокированы"}, None
        if path == "/api/pull":
            add, u["add"] = u["add"], 0
            u["bal"] = max(0, int(b.get("bal", 0)) + add)
            u["inv"] = [[str(n)[:40], int(p)] for n, p in b.get("inv", [])[:200]]
            return {"ok": True, "add": add}, None
        if path == "/api/promo":
            p = DB["promos"].get(str(b.get("code", "")).upper())
            if not p or name in p["used"] or len(p["used"]) >= p["uses"]:
                return {"ok": False, "error": "Промокод недоступен"}, None
            p["used"].append(name)
            log(f"@{name} активировал промокод")
            return {"ok": True, "amount": p["amount"]}, None
        if path == "/api/state":
            for line in b.get("log", [])[:20]:
                log(f"@{name}: {str(line)[:100]}")
            wins = [f"🎁 {str(n)[:40]} ({int(p)} ⭐)" for n, p in b.get("drops", [])[:10] if DB["min"] and int(p) >= DB["min"]]
            return {"ok": True}, f"🎉 @{name} выиграл:\n" + "\n".join(wins) if wins else None
        return {"ok": False, "error": "Нет такого адреса"}, None


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    server = ThreadingHTTPServer(("0.0.0.0", port), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    bot.infinity_polling()
