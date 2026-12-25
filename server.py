import os, json, hmac, hashlib, asyncio, threading, time
from urllib.parse import parse_qsl
import requests
from flask import Flask, request, jsonify
from aiogram import Bot, Dispatcher, types
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

BOT_TOKEN = os.environ["BOT_TOKEN"]
WITHDRAW_GROUP_ID = int(os.environ["WITHDRAW_GROUP_ID"])
VIP_GROUP_ID = int(os.environ["VIP_GROUP_ID"])
ADMIN_ID = int(os.environ["ADMIN_ID"])
MIN_WITHDRAW = 3000

CH1 = "@farmingalive_updates"
CH2 = "@farmingalive_chat"
APP_URL = "https://rifat14-dev.github.io/my-mini-app/"
API = f"https://api.telegram.org/bot{BOT_TOKEN}"

app = Flask(__name__)

loop = asyncio.new_event_loop()
bot = None
dp = None
ready = threading.Event()


def run_loop():
    global bot, dp
    asyncio.set_event_loop(loop)
    bot = Bot(BOT_TOKEN)
    dp = Dispatcher()
    register_handlers()
    print("LOOP STARTED", flush=True)
    ready.set()
    loop.run_forever()


withdrawals = {}
vip_orders = {}
vip_users = {}
counter = {"w": 0, "v": 0}


def tg(method, payload):
    try:
        return requests.post(f"{API}/{method}", json=payload, timeout=10).json()
    except Exception as e:
        print("TG ERROR:", method, repr(e), flush=True)
        return {"ok": False}


def check_init_data(init_data):
    data = dict(parse_qsl(init_data, keep_blank_values=True))
    received = data.pop("hash", None)
    if not received or "user" not in data:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, received):
        return None
    return json.loads(data["user"])


async def joined(user_id):
    for ch in (CH1, CH2):
        try:
            print("CHECKING", ch, flush=True)
            m = await asyncio.wait_for(bot.get_chat_member(ch, user_id), timeout=8)
            print("CHECK OK", ch, m.status, flush=True)
        except Exception as e:
            print("CHAT MEMBER ERROR:", ch, repr(e), flush=True)
            return False
        if m.status in ("left", "kicked"):
            return False
    return True


def join_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Join Updates", url="https://t.me/farmingalive_updates")],
        [InlineKeyboardButton(text="💬 Join Chat", url="https://t.me/farmingalive_chat")],
        [InlineKeyboardButton(text="✅ I Joined", callback_data="check")],
    ])


def app_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌾 Play Now", web_app=WebAppInfo(url=APP_URL))]
    ])


def register_handlers():
    @dp.message(CommandStart())
    async def start(msg: types.Message):
        print("START received from", msg.from_user.id, flush=True)
        if await joined(msg.from_user.id):
            await msg.answer("Welcome back, farmer! 🌾", reply_markup=app_kb())
        else:
            await msg.answer(
                "Welcome to Farming Alive 🌾\n\nPlease join both channels to continue 👇",
                reply_markup=join_kb(),
            )
        print("START replied", flush=True)

    @dp.callback_query(lambda c: c.data == "check")
    async def check(cb: types.CallbackQuery):
        if await joined(cb.from_user.id):
            await cb.message.answer("Verified ✅ Let's farm!", reply_markup=app_kb())
            await cb.answer()
        else:
            await cb.answer("Please join both channels first!", show_alert=True)


threading.Thread(target=run_loop, daemon=True).start()
ready.wait(timeout=15)


VIP_DAYS = {1: 3, 2: 5, 3: 7}
VIP_PRICE = {1: "0.15 cent", 2: "0.25 cent", 3: "0.40 cent"}


@app.post("/vip/order")
def vip_order():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    lv = int(body.get("level", 0))
    if lv not in VIP_DAYS:
        return jsonify(ok=False, error="bad level"), 400

    counter["v"] += 1
    oid = str(counter["v"])
    vip_orders[oid] = {"user_id": user["id"], "level": lv, "status": "Pending"}

    text = (
        f"👑 VIP order #{oid}\n"
        f"User: {user.get('first_name', '')} (ID: {user['id']})\n"
        f"VIP {lv} — {VIP_PRICE[lv]} — {VIP_DAYS[lv]} days"
    )
    tg("sendMessage", {
        "chat_id": VIP_GROUP_ID,
        "text": text,
        "reply_markup": {"inline_keyboard": [[
            {"text": "✅ Confirm", "callback_data": f"vconf:{oid}"},
            {"text": "❌ Cancel", "callback_data": f"vcanc:{oid}"},
        ]]},
    })
    return jsonify(ok=True)


@app.get("/vip/status")
def vip_status():
    uid = int(request.args.get("user_id", 0))
    v = vip_users.get(uid)
    if not v or v["until"] < time.time():
        return jsonify(ok=True, level=0)
    return jsonify(ok=True, level=v["level"], until=v["until"])


@app.post("/withdraw")
def withdraw():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    amount = int(body.get("amount", 0))
    if amount < MIN_WITHDRAW:
        return jsonify(ok=False, error="minimum 3000"), 400
    if any(w["user_id"] == user["id"] and w["status"] == "Pending" for w in withdrawals.values()):
        return jsonify(ok=False, error="pending request ache"), 400

    counter["w"] += 1
    wid = str(counter["w"])
    withdrawals[wid] = {"user_id": user["id"], "amount": amount, "status": "Pending"}
    text = (
        f"💸 Withdraw #{wid}\n"
        f"User: {user.get('first_name', '')} (ID: {user['id']})\n"
        f"Amount: {amount}"
    )
    tg("sendMessage", {
        "chat_id": WITHDRAW_GROUP_ID,
        "text": text,
        "reply_markup": {"inline_keyboard": [[
            {"text": "✅ Accept", "callback_data": f"wacc:{wid}"},
            {"text": "❌ Decline", "callback_data": f"wdec:{wid}"},
        ]]},
    })
    return jsonify(ok=True)


@app.post("/tg")
def telegram_webhook():
    upd = request.get_json(force=True, silent=True) or {}
    print("KEYS:", list(upd.keys()), "MSG:", "message" in upd, flush=True)

    try:
        update_obj = types.Update.model_validate(upd)
        print("PARSED OK", flush=True)
        print("CALLING FEED", flush=True)
        fut = asyncio.run_coroutine_threadsafe(
            dp.feed_update(bot, update_obj), loop
        )
        print("FUTURE STATE:", fut.done(), flush=True)

        def done(f):
            exc = f.exception()
            if exc:
                print("FEED ERROR:", repr(exc), flush=True)
            else:
                print("FEED DONE", flush=True)

        fut.add_done_callback(done)
    except Exception as e:
        print("WEBHOOK SETUP ERROR:", repr(e), flush=True)

    cq = upd.get("callback_query")
    if not cq:
        return "ok"

    if cq["from"]["id"] != ADMIN_ID:
        tg("answerCallbackQuery", {
            "callback_query_id": cq["id"],
            "text": "Ney permission",
            "show_alert": True,
        })
        return "ok"

    data = cq.get("data", "")
    msg = cq["message"]
    if ":" not in data:
        return "ok"
    action, oid = data.split(":", 1)

    if action in ("vconf", "vcanc"):
        o = vip_orders.get(oid)
        if not o or o["status"] != "Pending":
            tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Already handled"})
            return "ok"
        if action == "vconf":
            o["status"] = "Confirmed"
            until = time.time() + VIP_DAYS[o["level"]] * 86400
            vip_users[o["user_id"]] = {"level": o["level"], "until": until}
            tg("sendMessage", {"chat_id": o["user_id"], "text": f"👑 VIP {o['level']} activated!"})
            status = "CONFIRMED ✅"
        else:
            o["status"] = "Cancelled"
            status = "CANCELLED ❌"
        tg("editMessageText", {
            "chat_id": msg["chat"]["id"],
            "message_id": msg["message_id"],
            "text": msg["text"] + f"\n\nStatus: {status}",
        })

    elif action in ("wacc", "wdec"):
        w = withdrawals.get(oid)
        if not w or w["status"] != "Pending":
            tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Already handled"})
            return "ok"
        if action == "wacc":
            w["status"] = "Accepted"
            user_text = f"✅ Your withdrawal of {w['amount']} has been sent."
            status = "ACCEPTED ✅"
        else:
            w["status"] = "Declined"
            user_text = f"❌ Your withdrawal request of {w['amount']} was declined."
            status = "DECLINED ❌"
        tg("sendMessage", {"chat_id": w["user_id"], "text": user_text})
        tg("editMessageText", {
            "chat_id": msg["chat"]["id"],
            "message_id": msg["message_id"],
            "text": msg["text"] + f"\n\nStatus: {status}",
        })

    tg("answerCallbackQuery", {"callback_query_id": cq["id"]})
    return "ok"


@app.get("/getme")
def getme():
    return jsonify(tg("getMe", {}))


@app.get("/setwebhook")
def setwebhook():
    url = os.environ.get("RENDER_EXTERNAL_URL", "") + "/tg"
    return jsonify(tg("setWebhook", {"url": url}))


@app.get("/ping")
def ping():
    fut = asyncio.run_coroutine_threadsafe(bot.get_me(), loop)
    try:
        me = fut.result(timeout=10)
        return f"BOT OK: {me.username}"
    except Exception as e:
        return f"BOT ERROR: {repr(e)}"


@app.get("/")
def home():
    return "Farming Alive server running"
