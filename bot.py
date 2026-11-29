"""
Gateway X - Telegram Payment Bot
Button dabao -> Rs 1 ka order -> QR -> payment aate hi auto verify (har 2 sec check)

Environment variables (Render me set karo):
    BOT_TOKEN    - BotFather wala token          (zaroori)
    API_KEY      - Gateway X wali api key (gwx_...) (zaroori)
    UPI_ID       - default: vanshx9@ybl
    PAYEE_NAME   - default: VanshX
    GATEWAY_URL  - default: https://fk-01.onrender.com
"""
import asyncio
import io
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import quote

import qrcode
import requests
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

# ----------------------------- CONFIG -----------------------------
BOT_TOKEN = os.environ["BOT_TOKEN"]
API_KEY = os.environ["API_KEY"]
UPI_ID = os.environ.get("UPI_ID", "vanshx9@ybl")
PAYEE_NAME = os.environ.get("PAYEE_NAME", "VanshX")
GATEWAY = os.environ.get("GATEWAY_URL", "https://fk-01.onrender.com").rstrip("/")
PORT = int(os.environ.get("PORT", 10000))

PRICE = 1            # rupees
POLL_EVERY = 2       # seconds
ORDER_TTL = 1800     # server 30 min baad order expire karta hai

HEADERS = {"X-API-Key": API_KEY, "Content-Type": "application/json"}

logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
log = logging.getLogger("gwx-bot")
logging.getLogger("httpx").setLevel(logging.WARNING)

# user_id -> {"order_id": str, "task": asyncio.Task}
ACTIVE = {}


# --------------------------- GATEWAY CALLS ---------------------------
def gw_create(order_id: str, amount: float):
    """Returns (ok, data_dict). Server soya ho to 60s tak wait karta hai."""
    r = requests.post(
        f"{GATEWAY}/api/order",
        json={"order_id": order_id, "amount": amount},
        headers=HEADERS,
        timeout=60,
    )
    try:
        data = r.json()
    except Exception:
        data = {"error": f"HTTP {r.status_code}"}
    return r.ok, data


def gw_verify(order_id: str):
    r = requests.get(f"{GATEWAY}/api/verify/{order_id}", headers=HEADERS, timeout=15)
    r.raise_for_status()
    return r.json()


# ------------------------------ HELPERS ------------------------------
def make_qr(amount: float, order_id: str) -> io.BytesIO:
    link = (
        f"upi://pay?pa={UPI_ID}&pn={quote(PAYEE_NAME)}"
        f"&am={amount:.2f}&cu=INR&tn={quote('Order ' + order_id)}"
    )
    img = qrcode.make(link)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    buf.name = "qr.png"
    return buf


def pay_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(f"💳  𝗣𝗮𝘆 ₹{PRICE}", callback_data="pay")]])


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("❌  𝗖𝗮𝗻𝗰𝗲𝗹", callback_data="cancel")]])


WELCOME = (
    "✨ <b>𝗪𝗲𝗹𝗰𝗼𝗺𝗲 𝘁𝗼 𝗚𝗮𝘁𝗲𝘄𝗮𝘆 𝗫</b> ✨\n"
    "━━━━━━━━━━━━━━━━━━\n"
    "⚡ Fast  •  🔒 Secure  •  🤖 Auto-Verified\n\n"
    f"💰 <b>𝗣𝗿𝗶𝗰𝗲:</b> ₹{PRICE}\n"
    "📲 Neeche button dabao, QR scan karo aur pay karo.\n"
    "✅ Payment hote hi yahan apne aap confirm ho jayega.\n"
    "━━━━━━━━━━━━━━━━━━"
)


async def safe_edit_caption(bot, chat_id, msg_id, text):
    try:
        await bot.edit_message_caption(
            chat_id=chat_id,
            message_id=msg_id,
            caption=text,
            parse_mode=ParseMode.HTML,
            reply_markup=None,
        )
    except Exception as e:
        log.warning("edit caption failed: %s", e)


# ------------------------------ WATCHER ------------------------------
async def watch_order(app: Application, uid: int, chat_id: int, msg_id: int, order_id: str, amount: float):
    """Har 2 second me order status check karta hai."""
    deadline = time.time() + ORDER_TTL
    try:
        while time.time() < deadline:
            await asyncio.sleep(POLL_EVERY)
            try:
                data = await asyncio.to_thread(gw_verify, order_id)
            except Exception as e:
                log.warning("verify error (%s): %s", order_id, e)
                continue

            status = data.get("status")
            if status == "paid":
                utr = data.get("utr") or "N/A"
                text = (
                    "✅ <b>𝗣𝗔𝗬𝗠𝗘𝗡𝗧 𝗩𝗘𝗥𝗜𝗙𝗜𝗘𝗗</b> ✅\n"
                    "━━━━━━━━━━━━━━━━━━\n"
                    f"💵 <b>Amount:</b> ₹{amount:.2f}\n"
                    f"🧾 <b>Order ID:</b> <code>{order_id}</code>\n"
                    f"🔖 <b>UTR:</b> <code>{utr}</code>\n"
                    "━━━━━━━━━━━━━━━━━━\n"
                    "🎉 Thank you! Payment mil gaya."
                )
                await safe_edit_caption(app.bot, chat_id, msg_id, text)
                await app.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML)
                return
            if status == "expired":
                break

        await safe_edit_caption(
            app.bot, chat_id, msg_id,
            "⌛ <b>𝗢𝗿𝗱𝗲𝗿 𝗘𝘅𝗽𝗶𝗿𝗲𝗱</b>\nPayment nahi mila. Dobara /start dabake naya order banao.",
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("watcher crashed")
    finally:
        cur = ACTIVE.get(uid)
        if cur and cur["order_id"] == order_id:
            ACTIVE.pop(uid, None)


# ------------------------------ HANDLERS ------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(WELCOME, parse_mode=ParseMode.HTML, reply_markup=pay_keyboard())


async def on_pay(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    chat_id = q.message.chat_id

    if uid in ACTIVE:
        await q.answer("⚠️ Ek payment pehle se pending hai. Pehle use pay ya cancel karo.", show_alert=True)
        return
    await q.answer("⏳ Order ban raha hai...")

    order_id = f"{uid}_{int(time.time())}"
    try:
        ok, data = await asyncio.to_thread(gw_create, order_id, PRICE)
    except Exception as e:
        log.warning("create error: %s", e)
        await context.bot.send_message(chat_id, "❌ Server se connect nahi hua. Thodi der baad try karo.")
        return

    if not ok or "pay_amount" not in data:
        await context.bot.send_message(chat_id, f"❌ Order nahi bana: {data.get('error', 'unknown error')}")
        return

    amount = float(data["pay_amount"])
    caption = (
        "🧾 <b>𝗣𝗮𝘆𝗺𝗲𝗻𝘁 𝗗𝗲𝘁𝗮𝗶𝗹𝘀</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"💵 <b>Pay Exactly:</b> ₹{amount:.2f}\n"
        f"🆔 <b>Order:</b> <code>{order_id}</code>\n"
        f"🏦 <b>UPI:</b> <code>{UPI_ID}</code>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "📷 QR scan karo (ya UPI ID pe bhejo).\n"
        f"⚠️ <b>Bilkul ₹{amount:.2f}</b> hi pay karna, warna verify nahi hoga.\n"
        "🔄 Auto-check chalu hai...  ⏱ 30 min valid"
    )
    msg = await context.bot.send_photo(
        chat_id,
        photo=make_qr(amount, order_id),
        caption=caption,
        parse_mode=ParseMode.HTML,
        reply_markup=cancel_keyboard(),
    )

    task = asyncio.create_task(watch_order(context.application, uid, chat_id, msg.message_id, order_id, amount))
    ACTIVE[uid] = {"order_id": order_id, "task": task, "chat_id": chat_id, "msg_id": msg.message_id}


async def on_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    info = ACTIVE.pop(uid, None)
    if not info:
        await q.answer("Koi active order nahi hai.", show_alert=True)
        return
    info["task"].cancel()
    await q.answer("Order cancel kar diya.")
    await safe_edit_caption(
        context.bot, info["chat_id"], info["msg_id"],
        "❌ <b>𝗢𝗿𝗱𝗲𝗿 𝗖𝗮𝗻𝗰𝗲𝗹𝗹𝗲𝗱</b>\nNaya order ke liye /start dabao.",
    )


# --------------------- RENDER KE LIYE PORT WALA SERVER ---------------------
class Ping(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Gateway X bot is running")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def run_web():
    HTTPServer(("0.0.0.0", PORT), Ping).serve_forever()


# --------------------------------- MAIN ---------------------------------
def main():
    threading.Thread(target=run_web, daemon=True).start()
    log.info("Web server on port %s", PORT)

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(on_pay, pattern="^pay$"))
    app.add_handler(CallbackQueryHandler(on_cancel, pattern="^cancel$"))
    log.info("Bot started")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
