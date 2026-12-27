import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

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
        "🌌 Galaxy Cases\n\nОткрывай кейсы, делай апгрейды и играй!",
        reply_markup=menu,
    )


class Health(BaseHTTPRequestHandler):
    # Render ждёт, что веб-сервис слушает порт
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    bot.infinity_polling()
