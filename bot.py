import os, json, time, asyncio, io, signal, threading
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
import requests
import qrcode
from flask import Flask, request
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity
from telegram.ext import (ApplicationBuilder, CommandHandler, CallbackQueryHandler,
                          MessageHandler, ContextTypes, filters)

# ================== CONFIG (Render Environment Variables) ==================
BOT_TOKEN = os.environ["9085661972:AAG7X-A5R-CblMfsxoR_sfrXpCWmoMaNdrk"]
PAY_API_KEY = os.environ["gwx_Rdlxuj8ZQrild9Lv97L1HPXBg7OS-liF"]
GATEWAY_URL = os.environ.get("GATEWAY_URL", "https://mdxm85djgi.apps.bot-hosting.cloud").rstrip("/")
UPI_ID = os.environ.get("UPI_ID", "vansh111@naviaxis")
PAYEE_NAME = os.environ.get("PAYEE_NAME", "Payment")
PORT = int(os.environ.get("PORT", 10000))
STOP_SECRET = os.environ.get("STOP_SECRET", "Hackerbaby")
DATA_FILE = "bot_data.json"
FIXED_AMOUNT = 10               # har payment ka requested amount
POLL_SECONDS = 2
POLL_TIMEOUT = 30 * 60          # gateway ka TTL 1800 sec hai
IST = timezone(timedelta(hours=5, minutes=30))

# ================== FONT STYLE ==================
def style(text: str) -> str:
    out = []
    for ch in text:
        if 'A' <= ch <= 'Z':
            out.append(chr(0x1D608 + (ord(ch) - ord('A'))))
        elif 'a' <= ch <= 'z':
            out.append(chr(0x1D622 + (ord(ch) - ord('a'))))
        elif '0' <= ch <= '9':
            out.append(chr(0x1D7EC + (ord(ch) - ord('0'))))
        else:
            out.append(ch)
    return "".join(out)

def style_block(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        if line.startswith("http") or "@" in line:
            lines.append(line)
        else:
            lines.append(style(line))
    return "\n".join(lines)

def u16len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2

def quote_entities(text: str):
    return [MessageEntity(type=MessageEntity.BLOCKQUOTE, offset=0, length=u16len(text))]

# ================== DATA ==================
def now_str():
    return datetime.now(IST).strftime("%d-%m-%Y %H:%M:%S")

def today_prefix():
    return datetime.now(IST).strftime("%d-%m-%Y")

def load_data():
    d = {}
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE) as f:
            d = json.load(f)
    d.setdefault("owner_id", None)
    d.setdefault("welcome_text", "Pay below to get access.")
    d.setdefault("links", [])
    d.setdefault("orders", [])
    return d

def save_data():
    with open(DATA_FILE, "w") as f:
        json.dump(data, f)

data = load_data()
pending_owner = {}   # {uid: "text" | "links"}
active_orders = {}   # {uid: order_id}

def is_owner(uid):
    return data["owner_id"] is not None and uid == data["owner_id"]

def record_order(order_id, user, chat_id, amount, pay_amount):
    data["orders"].append({
        "order_id": order_id,
        "uid": user.id,
        "chat_id": chat_id,
        "username": user.username or "",
        "name": user.first_name or "",
        "amount": amount,
        "pay_amount": pay_amount,
        "status": "pending",
        "created": now_str(),
        "created_ts": time.time(),
        "paid_at": "",
    })
    save_data()

def set_order_status(order_id, status):
    for o in data["orders"]:
        if o["order_id"] == order_id:
            o["status"] = status
            if status == "paid":
                o["paid_at"] = now_str()
            break
    save_data()

# ================== PAYMENT GATEWAY ==================
def api_headers():
    return {"X-API-Key": PAY_API_KEY, "Content-Type": "application/json"}

def create_order(order_id, amount):
    r = requests.post(f"{GATEWAY_URL}/api/order", headers=api_headers(),
                      json={"order_id": order_id, "amount": amount}, timeout=60)
    d = r.json()
    if not r.ok or "pay_amount" not in d:
        raise RuntimeError(d.get("error", f"HTTP {r.status_code}"))
    return d

def verify_order(order_id):
    r = requests.get(f"{GATEWAY_URL}/api/verify/{order_id}", headers=api_headers(), timeout=15)
    if r.status_code == 404:
        return {"status": "unknown"}
    r.raise_for_status()
    return r.json()

def is_paid(resp: dict, expected_pay) -> bool:
    status = str(resp.get("status", "")).lower()
    if status not in ("paid", "success", "completed", "verified", "captured"):
        return False
    received = resp.get("pay_amount")
    if received is None:
        return True
    try:
        return float(received) >= float(expected_pay) - 0.01
    except (TypeError, ValueError):
        return False

def upi_link(order_id, amount):
    return (f"upi://pay?pa={UPI_ID}&pn={quote(PAYEE_NAME)}"
            f"&am={amount:.2f}&cu=INR&tn={quote('Order ' + order_id)}")

def make_qr(link) -> io.BytesIO:
    img = qrcode.make(link, box_size=8, border=2)
    bio = io.BytesIO()
    img.save(bio, "PNG")
    bio.seek(0)
    return bio

async def wait_for_payment(bot, chat_id, uid, order_id, pay_amount):
    start = time.time()
    try:
        while time.time() - start < POLL_TIMEOUT:
            try:
                resp = await asyncio.to_thread(verify_order, order_id)
                print(f"[VERIFY {order_id}] {resp}", flush=True)
                if is_paid(resp, pay_amount):
                    set_order_status(order_id, "paid")
                    links_text = "\n".join(data["links"]) if data["links"] else "Owner has not set any links yet."
                    msg = (f"✅ Payment verified!\n"
                           f"Amount received: ₹{pay_amount:.2f}\n"
                           f"UTR: {resp.get('utr') or 'N/A'}\n\n"
                           f"🔗 Your links:\n{links_text}\n\n"
                           f"Enjoy! Thanks for trusting us 🙏")
                    text = style_block(msg)
                    await bot.send_message(chat_id, text, entities=quote_entities(text))
                    return
            except Exception as e:
                print(f"[VERIFY ERROR {order_id}] {e}", flush=True)
            await asyncio.sleep(POLL_SECONDS)
        set_order_status(order_id, "expired")
        t = style("Payment timed out. Send /start to pay again.")
        await bot.send_message(chat_id, t, entities=quote_entities(t))
    finally:
        active_orders.pop(uid, None)

async def resume_pending(application):
    for o in data["orders"]:
        if o["status"] != "pending":
            continue
        if time.time() - o.get("created_ts", 0) >= POLL_TIMEOUT or "chat_id" not in o:
            set_order_status(o["order_id"], "expired")
            continue
        active_orders[o["uid"]] = o["order_id"]
        asyncio.create_task(wait_for_payment(application.bot, o["chat_id"], o["uid"],
                                             o["order_id"], o.get("pay_amount", o["amount"])))
        print(f"[RESUME] {o['order_id']}", flush=True)

# ================== USER HANDLERS ==================
async def start_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if data["owner_id"] is None:
        data["owner_id"] = user.id
        save_data()

    raw = (f"WELCOME {user.first_name}\n"
           f"User Name: @{user.username or 'none'}\n"
           f"User ID: {user.id}\n\n"
           f"{data['welcome_text']}")
    text = style_block(raw)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("💳 " + style("Pay"), callback_data="pay")]])
    await update.message.reply_text(text, entities=quote_entities(text), reply_markup=kb)

async def pay_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    chat_id = q.message.chat_id

    if uid in active_orders:
        t = style("You already have a pending payment. Please complete it first.")
        await ctx.bot.send_message(chat_id, t, entities=quote_entities(t))
        return

    order_id = f"O{uid}{int(time.time())}"

    try:
        d = await asyncio.to_thread(create_order, order_id, FIXED_AMOUNT)
    except Exception as e:
        t = style("Could not create the order. Please try again later.")
        await ctx.bot.send_message(chat_id, t, entities=quote_entities(t))
        print(f"[ORDER ERROR {order_id}] {e}", flush=True)
        return

    pay_amount = float(d["pay_amount"])
    record_order(order_id, q.from_user, chat_id, FIXED_AMOUNT, pay_amount)
    active_orders[uid] = order_id

    caption = style_block(f"Pay exactly: ₹{pay_amount:.2f}\n"
                          f"Order ID: {order_id}\n\n"
                          f"Scan the QR and pay this exact amount.\n"
                          f"Payment will be verified automatically ✅")
    qr = make_qr(upi_link(order_id, pay_amount))
    await ctx.bot.send_photo(chat_id, photo=qr, caption=caption,
                             caption_entities=quote_entities(caption))

    asyncio.create_task(wait_for_payment(ctx.bot, chat_id, uid, order_id, pay_amount))

# ================== OWNER REPORTS ==================
def stats_text():
    orders = data["orders"]
    paid = [o for o in orders if o["status"] == "paid"]
    pending = [o for o in orders if o["status"] == "pending"]
    expired = [o for o in orders if o["status"] == "expired"]
    revenue = sum(float(o.get("pay_amount", o["amount"])) for o in paid)
    raw = (f"📊 Stats\n\n"
           f"Total QR generated: {len(orders)}\n"
           f"Successful payments: {len(paid)}\n"
           f"Pending: {len(pending)}\n"
           f"Expired: {len(expired)}\n"
           f"Total revenue: ₹{revenue:.2f}")
    return style_block(raw)

def paid_users_text(limit=30):
    paid = [o for o in data["orders"] if o["status"] == "paid"]
    if not paid:
        return style("No successful payments yet.")
    lines = []
    for o in reversed(paid[-limit:]):
        uname = f"@{o['username']}" if o["username"] else "no username"
        lines.append(f"{o['paid_at']} | {o['name']} ({uname}) | ID {o['uid']} | "
                     f"₹{o.get('pay_amount', o['amount'])} | {o['order_id']}")
    return style("✅ Successful payments (latest first)") + "\n\n" + "\n".join(lines)

def today_activity_text():
    today = today_prefix()
    todays = [o for o in data["orders"] if o["created"].startswith(today)]
    if not todays:
        return style("No orders created today yet.")
    status_icon = {"paid": "✅", "pending": "⏳", "expired": "❌"}
    lines = []
    for o in reversed(todays[-40:]):
        uname = f"@{o['username']}" if o["username"] else "no username"
        icon = status_icon.get(o["status"], "?")
        lines.append(f"{icon} {o['created'][11:]} | {o['name']} ({uname}) | ID {o['uid']} | "
                     f"₹{o.get('pay_amount', o['amount'])} | {o['status']}")
    return style(f"📋 Today's activity ({len(todays)} orders)") + "\n\n" + "\n".join(lines)

# ================== OWNER PANEL ==================
async def owner_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        t = style("Only the owner can access this panel.")
        await update.message.reply_text(t, entities=quote_entities(t))
        return
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 " + style("Stats"), callback_data="own_stats")],
        [InlineKeyboardButton("👥 " + style("Paid Users"), callback_data="own_paid")],
        [InlineKeyboardButton("📋 " + style("Today's Activity"), callback_data="own_today")],
        [InlineKeyboardButton("📝 " + style("Set Welcome Text"), callback_data="own_text")],
        [InlineKeyboardButton("🔗 " + style("Set Bot Links"), callback_data="own_links")],
        [InlineKeyboardButton("👀 " + style("Show Settings"), callback_data="own_show")],
    ])
    t = style("👑 Owner Panel")
    await update.message.reply_text(t, entities=quote_entities(t), reply_markup=kb)

async def owner_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not is_owner(uid):
        t = style("Only the owner can do this.")
        await q.message.reply_text(t, entities=quote_entities(t))
        return

    if q.data == "own_stats":
        t = stats_text()
        await q.message.reply_text(t, entities=quote_entities(t))
    elif q.data == "own_paid":
        t = paid_users_text()[:4000]
        await q.message.reply_text(t, entities=quote_entities(t))
    elif q.data == "own_today":
        t = today_activity_text()[:4000]
        await q.message.reply_text(t, entities=quote_entities(t))
    elif q.data == "own_text":
        pending_owner[uid] = "text"
        t = style("Send the text to show below the welcome message.")
        await q.message.reply_text(t, entities=quote_entities(t))
    elif q.data == "own_links":
        pending_owner[uid] = "links"
        t = style("Send the bot links, one link per line.") + "\nhttps://t.me/+abc\nhttps://t.me/+xyz"
        await q.message.reply_text(t, entities=quote_entities(t))
    elif q.data == "own_show":
        links = "\n".join(data["links"]) or "(none)"
        t = (style_block(f"Amount: ₹{FIXED_AMOUNT}\n\nWelcome text:\n{data['welcome_text']}")
             + "\n\n" + style("Links:") + "\n" + links)
        await q.message.reply_text(t, entities=quote_entities(t))

async def owner_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in pending_owner:
        return
    step = pending_owner.pop(uid)
    text = (update.message.text or "").strip()

    if step == "text":
        data["welcome_text"] = text
        save_data()
        t = style("✅ Welcome text saved.")
        await update.message.reply_text(t, entities=quote_entities(t))

    elif step == "links":
        links = [l.strip() for l in text.splitlines() if l.strip()]
        data["links"] = links
        save_data()
        t = style(f"✅ {len(links)} link(s) saved.")
        await update.message.reply_text(t, entities=quote_entities(t))

async def check_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        return
    if not ctx.args:
        await update.message.reply_text("Use: /check <order_id>")
        return
    try:
        resp = await asyncio.to_thread(verify_order, ctx.args[0])
        await update.message.reply_text(
            f"Raw response:\n{json.dumps(resp, indent=2, ensure_ascii=False)[:3500]}")
    except Exception as e:
        await update.message.reply_text(f"Error: {e}")

# ================== FLASK: HEALTH + REMOTE STOP ==================
web = Flask(__name__)

@web.get("/health")
def health():
    return {"status": "ok"}

@web.post("/stop")
def stop_bot():
    token = request.headers.get("X-Stop-Key") or request.args.get("key")
    if token != STOP_SECRET:
        return {"status": "error", "message": "unauthorized"}, 401

    def shutdown():
        time.sleep(1)
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=shutdown, daemon=True).start()
    return {"status": "stopping"}

def run_flask():
    web.run(host="0.0.0.0", port=PORT)

# ================== MAIN ==================
async def on_startup(application):
    await resume_pending(application)

app = (ApplicationBuilder()
       .token(BOT_TOKEN)
       .post_init(on_startup)
       .build())
app.add_handler(CommandHandler("start", start_cmd))
app.add_handler(CommandHandler("owner", owner_cmd))
app.add_handler(CommandHandler("check", check_cmd))
app.add_handler(CallbackQueryHandler(pay_cb, pattern="^pay$"))
app.add_handler(CallbackQueryHandler(owner_cb, pattern="^own_"))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, owner_text))

threading.Thread(target=run_flask, daemon=True).start()
app.run_polling(drop_pending_updates=True)
