import os, json, hmac, hashlib, time
from urllib.parse import parse_qsl
import requests
from flask import Flask, request, jsonify

BOT_TOKEN = os.environ["BOT_TOKEN"]
WITHDRAW_GROUP_ID = int(os.environ["WITHDRAW_GROUP_ID"])
VIP_GROUP_ID = int(os.environ["VIP_GROUP_ID"])
CHAT_ID = int(os.environ["CHAT_ID"])
CHANNEL_ID = int(os.environ["CHANNEL_ID"])
ADMIN_ID = int(os.environ["ADMIN_ID"])
MIN_WITHDRAW = 3000

APP_URL = "https://rifat14-dev.github.io/my-mini-app/"
API = f"https://api.telegram.org/bot{BOT_TOKEN}"

app = Flask(__name__)

withdrawals = {}
vip_orders = {}
vip_users = {}
counter = {"w": 0, "v": 0}

VIP_DAYS = {1: 3, 2: 5, 3: 7}
VIP_PRICE = {1: "0.15 cent", 2: "0.25 cent", 3: "0.40 cent"}


def tg(method, payload):
    try:
        r = requests.post(f"{API}/{method}", json=payload, timeout=10)
        return r.json()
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


def is_member(chat_id, user_id):
    r = tg("getChatMember", {"chat_id": chat_id, "user_id": user_id})
    if not r.get("ok"):
        print("MEMBER CHECK FAIL:", chat_id, r, flush=True)
        return False
    return r["result"]["status"] not in ("left", "kicked")


def joined(user_id):
    return is_member(CHANNEL_ID, user_id) and is_member(CHAT_ID, user_id)


def join_markup():
    return {"inline_keyboard": [
        [{"text": "📢 Join Updates", "url": "https://t.me/farmingalive_updates"}],
        [{"text": "💬 Join Chat", "url": "https://t.me/farmingalive_chat"}],
        [{"text": "✅ I Joined", "callback_data": "check"}],
    ]}


def app_markup():
    return {"inline_keyboard": [
        [{"text": "🌾 Play Now", "web_app": {"url": APP_URL}}]
    ]}


def send_start(chat_id, user_id):
    if joined(user_id):
        tg("sendMessage", {"chat_id": chat_id, "text": "Welcome back, farmer! 🌾", "reply_markup": app_markup()})
    else:
        tg("sendMessage", {
            "chat_id": chat_id,
            "text": "Welcome to Farming Alive 🌾\n\nPlease join both channels to continue 👇",
            "reply_markup": join_markup(),
        })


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
    print("UPDATE:", list(upd.keys()), flush=True)

    msg = upd.get("message")
    if msg and msg.get("text", "").startswith("/start"):
        send_start(msg["chat"]["id"], msg["from"]["id"])
        return "ok"

    cq = upd.get("callback_query")
    if not cq:
        return "ok"

    cq_id = cq["id"]
    from_id = cq["from"]["id"]
    data = cq.get("data", "")
    m = cq.get("message", {})
    chat_id = m.get("chat", {}).get("id")
    message_id = m.get("message_id")

    if data == "check":
        if joined(from_id):
            tg("sendMessage", {"chat_id": from_id, "text": "Verified ✅ Let's farm!", "reply_markup": app_markup()})
            tg("answerCallbackQuery", {"callback_query_id": cq_id})
        else:
            tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Please join both channels first!", "show_alert": True})
        return "ok"

    if from_id != ADMIN_ID:
        tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Ney permission", "show_alert": True})
        return "ok"

    if ":" not in data:
        return "ok"
    action, oid = data.split(":", 1)

    if action in ("vconf", "vcanc"):
        o = vip_orders.get(oid)
        if not o or o["status"] != "Pending":
            tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Already handled"})
            return "ok"
        if action == "vconf":
            o["status"] = "Confirmed"
            vip_users[o["user_id"]] = {"level": o["level"], "until": time.time() + VIP_DAYS[o["level"]] * 86400}
            tg("sendMessage", {"chat_id": o["user_id"], "text": f"👑 VIP {o['level']} activated!"})
            status = "CONFIRMED ✅"
        else:
            o["status"] = "Cancelled"
            status = "CANCELLED ❌"
        tg("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": m.get("text", "") + f"\n\nStatus: {status}"})

    elif action in ("wacc", "wdec"):
        w = withdrawals.get(oid)
        if not w or w["status"] != "Pending":
            tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Already handled"})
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
        tg("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": m.get("text", "") + f"\n\nStatus: {status}"})

    tg("answerCallbackQuery", {"callback_query_id": cq_id})
    return "ok"


@app.get("/getme")
def getme():
    return jsonify(tg("getMe", {}))


@app.get("/setwebhook")
def setwebhook():
    url = os.environ.get("RENDER_EXTERNAL_URL", "") + "/tg"
    return jsonify(tg("setWebhook", {"url": url}))


@app.get("/")
def home():
    return "Farming Alive server running"
