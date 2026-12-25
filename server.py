import os, json, hmac, hashlib, time
from urllib.parse import parse_qsl
import requests
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, request, jsonify

BOT_TOKEN = os.environ["BOT_TOKEN"]
WITHDRAW_GROUP_ID = int(os.environ["WITHDRAW_GROUP_ID"])
VIP_GROUP_ID = int(os.environ["VIP_GROUP_ID"])
CHAT_ID = int(os.environ["CHAT_ID"])
CHANNEL_ID = int(os.environ["CHANNEL_ID"])
ADMIN_ID = int(os.environ["ADMIN_ID"])
DATABASE_URL = os.environ["DATABASE_URL"]
MIN_WITHDRAW = 3000

APP_URL = "https://rifat14-dev.github.io/my-mini-app/"
API = f"https://api.telegram.org/bot{BOT_TOKEN}"

app = Flask(__name__)

VIP_DAYS = {1: 3, 2: 5, 3: 7}
VIP_PRICE = {1: "0.15 cent", 2: "0.25 cent", 3: "0.40 cent"}


def db():
    return psycopg2.connect(DATABASE_URL, sslmode="require", cursor_factory=RealDictCursor)


def db_test():
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select count(*) as n from users")
            return cur.fetchone()["n"]
    finally:
        conn.close()


def ensure_user(user):
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "insert into users (id, first_name) values (%s, %s) "
                "on conflict (id) do update set first_name = excluded.first_name "
                "returning id, first_name, coins, earned, last_bonus, streak, referred_by",
                (user["id"], user.get("first_name", "")),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    finally:
        conn.close()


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


@app.post("/me")
def me():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    row = ensure_user(user)
    vip_level = 0
    vip_until = 0
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select level, until from vip where user_id = %s", (user["id"],))
            v = cur.fetchone()
            if v and v["until"] > time.time():
                vip_level = v["level"]
                vip_until = v["until"]
    finally:
        conn.close()
    return jsonify(
        ok=True,
        id=row["id"],
        name=row["first_name"],
        coins=row["coins"],
        earned=row["earned"],
        streak=row["streak"],
        last_bonus=row["last_bonus"],
        vip_level=vip_level,
        vip_until=vip_until,
        referred_by=row["referred_by"],
    )


@app.get("/dbtest")
def dbtest():
    try:
        return jsonify(ok=True, users=db_test())
    except Exception as e:
        return jsonify(ok=False, error=repr(e)), 500


@app.post("/vip/order")
def vip_order():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    lv = int(body.get("level", 0))
    if lv not in VIP_DAYS:
        return jsonify(ok=False, error="bad level"), 400

    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "insert into vip_orders (user_id, level, status) values (%s, %s, 'Pending') returning id",
                (user["id"], lv),
            )
            oid = str(cur.fetchone()["id"])
        conn.commit()
    finally:
        conn.close()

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
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select level, until from vip where user_id = %s", (uid,))
            v = cur.fetchone()
    finally:
        conn.close()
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

    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "select id from withdrawals where user_id = %s and status = 'Pending' limit 1",
                (user["id"],),
            )
            if cur.fetchone():
                return jsonify(ok=False, error="pending request ache"), 400
            cur.execute(
                "insert into withdrawals (user_id, amount, status) values (%s, %s, 'Pending') returning id",
                (user["id"], amount),
            )
            wid = str(cur.fetchone()["id"])
        conn.commit()
    finally:
        conn.close()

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
    action, rid = data.split(":", 1)

    conn = db()
    try:
        with conn.cursor() as cur:
            if action in ("vconf", "vcanc"):
                cur.execute("select user_id, level, status from vip_orders where id = %s", (rid,))
                o = cur.fetchone()
                if not o or o["status"] != "Pending":
                    tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Already handled"})
                    return "ok"
                if action == "vconf":
                    until = int(time.time()) + VIP_DAYS[o["level"]] * 86400
                    cur.execute(
                        "insert into vip (user_id, level, until) values (%s, %s, %s) "
                        "on conflict (user_id) do update set level = excluded.level, until = excluded.until",
                        (o["user_id"], o["level"], until),
                    )
                    cur.execute("update vip_orders set status = 'Confirmed' where id = %s", (rid,))
                    tg("sendMessage", {"chat_id": o["user_id"], "text": f"👑 VIP {o['level']} activated!"})
                    status = "CONFIRMED ✅"
                else:
                    cur.execute("update vip_orders set status = 'Cancelled' where id = %s", (rid,))
                    status = "CANCELLED ❌"
                conn.commit()
                tg("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": m.get("text", "") + f"\n\nStatus: {status}"})

            elif action in ("wacc", "wdec"):
                cur.execute("select user_id, amount, status from withdrawals where id = %s", (rid,))
                w = cur.fetchone()
                if not w or w["status"] != "Pending":
                    tg("answerCallbackQuery", {"callback_query_id": cq_id, "text": "Already handled"})
                    return "ok"
                if action == "wacc":
                    cur.execute("update withdrawals set status = 'Accepted' where id = %s", (rid,))
                    user_text = f"✅ Your withdrawal of {w['amount']} has been sent."
                    status = "ACCEPTED ✅"
                else:
                    cur.execute("update withdrawals set status = 'Declined' where id = %s", (rid,))
                    user_text = f"❌ Your withdrawal request of {w['amount']} was declined."
                    status = "DECLINED ❌"
                conn.commit()
                tg("sendMessage", {"chat_id": w["user_id"], "text": user_text})
                tg("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": m.get("text", "") + f"\n\nStatus: {status}"})
    finally:
        conn.close()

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
