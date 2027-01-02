import os, json, hmac, hashlib, time, re, html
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

BEP20_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
VIP_DEPOSIT_ADDRESS = "0x809220989c40a6b7778a1f40316a9ab01d4f52ae"

app = Flask(__name__)


@app.after_request
def add_cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return resp


VIP_DAYS = {1: 3, 2: 5, 3: 7}
VIP_PRICE = {1: "0.15 cent", 2: "0.25 cent", 3: "0.40 cent"}
# ফিক্সড পরিমাণ (ডলার/সেন্ট ইউনিটে): ইউজার এর বাইরে যেতে পারবে না
VIP_AMOUNT = {1: 0.15, 2: 0.25, 3: 0.40}

DAY_REWARD = [100, 200, 300, 400, 500, 600, 700]
TIER_REWARD = 500
TIERS_AT = [10000, 30000, 50000, 100000, 500000, 1000000, 3000000,
            5000000, 10000000, 30000000, 50000000, 100000000, 500000000]
CROP_INFO = {
    "rice": {"time": 10, "ads": 2, "sell": 12},
    "corn": {"time": 20, "ads": 2, "sell": 30},
    "carrot": {"time": 30, "ads": 3, "sell": 50},
    "cauli": {"time": 45, "ads": 4, "sell": 80},
    "tomato": {"time": 60, "ads": 5, "sell": 120},
    "berry": {"time": 90, "ads": 6, "sell": 200},
}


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


def ensure_user(user, ref_id=None):
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "insert into users (id, first_name, referred_by) values (%s, %s, %s) "
                "on conflict (id) do update set first_name = excluded.first_name "
                "returning id, first_name, coins, earned, last_bonus, streak, referred_by",
                (user["id"], user.get("first_name", ""), ref_id),
            )
            row = cur.fetchone()
            if ref_id and row["referred_by"] is None and ref_id != user["id"]:
                cur.execute(
                    "update users set referred_by = %s where id = %s and referred_by is null",
                    (ref_id, user["id"]),
                )
                cur.execute("select referred_by from users where id = %s", (user["id"],))
                row = cur.fetchone()
        conn.commit()
        return row
    finally:
        conn.close()


def today_str():
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 6 * 3600))


def yesterday_str():
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 6 * 3600 - 86400))


def tg(method, payload):
    try:
        r = requests.post(f"{API}/{method}", json=payload, timeout=10)
        data = r.json()
        print("TG", method, "->", data, flush=True)
        return data
    except Exception as e:
        print("TG ERROR:", method, repr(e), flush=True)
        return {"ok": False, "description": repr(e)}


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


def parse_ref(init_data):
    data = dict(parse_qsl(init_data, keep_blank_values=True))
    start = data.get("start_param", "")
    if start.startswith("ref_"):
        try:
            return int(start[4:])
        except ValueError:
            return None
    return None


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
        [{"text": "📢 Join Updates", "url": "https://t.me/farmingalive_official"}],
        [{"text": "💬 Join Chat", "url": "https://t.me/farmingalive_updates"}],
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
    init = body.get("initData", "")
    user = check_init_data(init)
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    row = ensure_user(user, parse_ref(init))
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
        deposit_address=VIP_DEPOSIT_ADDRESS,
        vip_prices={str(k): v for k, v in VIP_PRICE.items()},
        vip_amounts={str(k): v for k, v in VIP_AMOUNT.items()},
    )


@app.post("/state")
def state_get():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    ensure_user(user)
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select coins, earned, streak, last_bonus, referred_by from users where id = %s", (user["id"],))
            u = cur.fetchone()
            cur.execute("select slot, crop, planted_at, watched from plots where user_id = %s", (user["id"],))
            plots = cur.fetchall()
            cur.execute("select tier from tiers_claimed where user_id = %s", (user["id"],))
            tiers = [r["tier"] for r in cur.fetchall()]
    finally:
        conn.close()
    return jsonify(ok=True, user=u, plots=plots, tiers=tiers)


@app.post("/referrals")
def referrals():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select count(*) as n from users where referred_by = %s", (user["id"],))
            friends = cur.fetchone()["n"]
            cur.execute(
                "select coalesce(sum(amount), 0) as total from referral_earnings where referrer_id = %s",
                (user["id"],),
            )
            total = cur.fetchone()["total"]
    finally:
        conn.close()
    return jsonify(ok=True, friends=friends, earned=int(total))


@app.post("/bonus")
def bonus():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    ensure_user(user)
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select last_bonus, streak from users where id = %s for update", (user["id"],))
            u = cur.fetchone()
            if u["last_bonus"] == today_str():
                return jsonify(ok=False, error="already claimed")
            streak = u["streak"] if u["last_bonus"] == yesterday_str() else 0
            if streak >= 7:
                streak = 0
            day = streak + 1
            reward = DAY_REWARD[day - 1]
            cur.execute(
                "update users set coins = coins + %s, streak = %s, last_bonus = %s where id = %s",
                (reward, day, today_str(), user["id"]),
            )
        conn.commit()
    finally:
        conn.close()
    return jsonify(ok=True, day=day, reward=reward)


@app.post("/plant")
def plant():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    slot = int(body.get("slot", -1))
    crop = body.get("crop", "")
    if slot < 0 or slot > 5 or crop not in CROP_INFO:
        return jsonify(ok=False, error="bad input"), 400
    ensure_user(user)
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select crop from plots where user_id = %s and slot = %s", (user["id"], slot))
            if cur.fetchone():
                return jsonify(ok=False, error="slot busy"), 400
            cur.execute(
                "insert into plots (user_id, slot, crop, planted_at) values (%s, %s, %s, %s)",
                (user["id"], slot, crop, int(time.time())),
            )
        conn.commit()
    finally:
        conn.close()
    return jsonify(ok=True)


@app.post("/claim")
def claim():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    slot = int(body.get("slot", -1))
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select crop, planted_at, watched from plots where user_id = %s and slot = %s for update", (user["id"], slot))
            p = cur.fetchone()
            if not p:
                return jsonify(ok=False, error="no plot"), 400
            info = CROP_INFO[p["crop"]]
            if time.time() - p["planted_at"] < info["time"]:
                return jsonify(ok=False, error="not ready"), 400
            watched = p["watched"] + 1
            if watched < info["ads"]:
                cur.execute("update plots set watched = %s where user_id = %s and slot = %s", (watched, user["id"], slot))
                conn.commit()
                return jsonify(ok=True, done=False, watched=watched, ads=info["ads"])
            sell = info["sell"]
            cur.execute("delete from plots where user_id = %s and slot = %s", (user["id"], slot))
            cur.execute(
                "update users set coins = coins + %s, earned = earned + %s where id = %s",
                (sell, sell, user["id"]),
            )
            cur.execute("select referred_by from users where id = %s", (user["id"],))
            ref = cur.fetchone()
            if ref and ref["referred_by"]:
                commission = sell * 5 // 100
                if commission > 0:
                    cur.execute("update users set coins = coins + %s where id = %s", (commission, ref["referred_by"]))
                    cur.execute(
                        "insert into referral_earnings (referrer_id, from_user_id, amount) values (%s, %s, %s)",
                        (ref["referred_by"], user["id"], commission),
                    )
        conn.commit()
    finally:
        conn.close()
    return jsonify(ok=True, done=True, sell=sell)


@app.post("/tier")
def tier_claim():
    body = request.get_json(force=True, silent=True) or {}
    user = check_init_data(body.get("initData", ""))
    if not user:
        return jsonify(ok=False, error="auth failed"), 403
    idx = int(body.get("tier", -1))
    if idx < 0 or idx >= len(TIERS_AT):
        return jsonify(ok=False, error="bad tier"), 400
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select earned from users where id = %s", (user["id"],))
            u = cur.fetchone()
            if not u or u["earned"] < TIERS_AT[idx]:
                return jsonify(ok=False, error="not unlocked"), 400
            cur.execute("select 1 from tiers_claimed where user_id = %s and tier = %s", (user["id"], idx))
            if cur.fetchone():
                return jsonify(ok=False, error="already claimed"), 400
            cur.execute("insert into tiers_claimed (user_id, tier) values (%s, %s)", (user["id"], idx))
            cur.execute("update users set coins = coins + %s where id = %s", (TIER_REWARD, user["id"]))
        conn.commit()
    finally:
        conn.close()
    return jsonify(ok=True, reward=TIER_REWARD)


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
    address = str(body.get("address", "")).strip()
    if lv not in VIP_DAYS:
        return jsonify(ok=False, error="bad level"), 400
    if not BEP20_RE.match(address):
        return jsonify(ok=False, error="Pathano BEP20 address thik na"), 400

    # পরিমাণ ক্লায়েন্ট থেকে নেওয়া হয় না, সার্ভার নিজের ফিক্সড মান ব্যবহার করে
    amount = VIP_AMOUNT[lv]

    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "insert into vip_orders (user_id, level, status, address) values (%s, %s, 'Pending', %s) returning id",
                (user["id"], lv, address),
            )
            oid = str(cur.fetchone()["id"])
        conn.commit()
    finally:
        conn.close()

    text = (
        f"👑 VIP order #{oid}\n"
        f"User ID: <code>{user['id']}</code>\n"
        f"VIP Level: {lv}\n"
        f"Amount: {amount:.2f} cent (fixed)\n"
        f"From: <code>{html.escape(address)}</code>"
    )
    res = tg("sendMessage", {
        "chat_id": VIP_GROUP_ID,
        "text": text,
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [[
            {"text": "✅ Accept", "callback_data": f"vconf:{oid}"},
            {"text": "❌ Decline", "callback_data": f"vcanc:{oid}"},
        ]]},
    })
    if not res.get("ok"):
        print("VIP SEND FAILED:", res, flush=True)
        return jsonify(ok=False, error="VIP group e pathano jay nai: " + str(res.get("description", ""))), 500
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
    address = str(body.get("address", "")).strip()
    if amount < MIN_WITHDRAW:
        return jsonify(ok=False, error="minimum 3000"), 400
    if not BEP20_RE.match(address):
        return jsonify(ok=False, error="Binance (BEP20) address thik na"), 400

    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute("select coins from users where id = %s for update", (user["id"],))
            u = cur.fetchone()
            if not u or u["coins"] < amount:
                return jsonify(ok=False, error="balance kom ache"), 400
            cur.execute(
                "select id from withdrawals where user_id = %s and status = 'Pending' limit 1",
                (user["id"],),
            )
            if cur.fetchone():
                return jsonify(ok=False, error="pending request ache"), 400
            cur.execute("update users set coins = coins - %s where id = %s", (amount, user["id"]))
            cur.execute(
                "insert into withdrawals (user_id, amount, status, address) values (%s, %s, 'Pending', %s) returning id",
                (user["id"], amount, address),
            )
            wid = str(cur.fetchone()["id"])
        conn.commit()
    finally:
        conn.close()

    usd = amount / 100000
    text = (
        f"💸 Withdraw #{wid}\n"
        f"User ID: <code>{user['id']}</code>\n"
        f"Name: {html.escape(str(user.get('first_name', '')))}\n"
        f"Amount: {amount} ধান = ${usd:.2f}\n"
        f"Binance (BEP20): <code>{html.escape(address)}</code>"
    )
    tg("sendMessage", {
        "chat_id": WITHDRAW_GROUP_ID,
        "text": text,
        "parse_mode": "HTML",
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
                    tg("sendMessage", {"chat_id": o["user_id"], "text": f"👑 Your VIP level {o['level']} is Active"})
                    status = "CONFIRMED ✅"
                else:
                    cur.execute("update vip_orders set status = 'Cancelled' where id = %s", (rid,))
                    tg("sendMessage", {"chat_id": o["user_id"], "text": "❌ Your payment is fake. VIP not activated."})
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
                    user_text = (
                        f"✅ আপনার উইথড্র পাঠানো হয়েছে।\n"
                        f"পরিমাণ: {w['amount']} ধান\n"
                        f"Binance (BEP20) এ পাঠানো হয়েছে।"
                    )
                    status = "ACCEPTED ✅"
                else:
                    cur.execute("update withdrawals set status = 'Declined' where id = %s", (rid,))
                    cur.execute("update users set coins = coins + %s where id = %s", (w["amount"], w["user_id"]))
                    user_text = f"❌ Your withdrawal request of {w['amount']} was declined. Coins refunded."
                    status = "DECLINED ❌"
                conn.commit()
                tg("sendMessage", {"chat_id": w["user_id"], "text": user_text})
                tg("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": m.get("text", "") + f"\n\nStatus: {status}"})
    finally:
        conn.close()

    tg("answerCallbackQuery", {"callback_query_id": cq_id})
    return "ok"


AD_SECRET = os.environ.get("AD_SECRET", "")


@app.get("/adreward")
def adreward():
    key = request.args.get("key", "")
    if not AD_SECRET or key != AD_SECRET:
        return jsonify(ok=False, error="forbidden"), 403
    print("AD REWARD CALLBACK:", dict(request.args), flush=True)
    return jsonify(ok=True)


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
