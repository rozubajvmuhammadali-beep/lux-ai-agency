import os
import sqlite3
import secrets
import logging
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

APP_NAME = "Lux AI Agency"
DB_PATH = os.getenv("DB_PATH", "lux_ai_agency.db")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
PUBLIC_URL = "https://lux-ai-agency.onrender.com"
CLAY_WEBHOOK_URL = os.getenv("CLAY_WEBHOOK_URL", "").strip()

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(APP_NAME)

app = FastAPI(title=APP_NAME)
security = HTTPBasic()


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id TEXT,
                customer_name TEXT,
                message TEXT NOT NULL,
                language TEXT DEFAULT 'unknown',
                status TEXT DEFAULT 'new',
                created_at TEXT NOT NULL
            )
        """)


init_db()


@app.on_event("startup")
async def register_telegram_webhook():
    if not BOT_TOKEN:
        logger.info("Telegram bot token is not configured; webhook setup skipped.")
        return
    payload = {
        "url": f"{PUBLIC_URL}/telegram/webhook",
        "allowed_updates": ["message"],
    }
    if WEBHOOK_SECRET:
        payload["secret_token"] = WEBHOOK_SECRET
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/setWebhook",
                json=payload,
            )
            result = response.json()
        if response.is_success and result.get("ok"):
            logger.info("Telegram webhook registered successfully.")
        else:
            logger.error("Telegram webhook registration failed (HTTP %s).", response.status_code)
    except Exception as exc:
        logger.error("Telegram webhook registration encountered an error: %s", type(exc).__name__)


def require_admin(credentials: HTTPBasicCredentials = Depends(security)):
    user_ok = secrets.compare_digest(credentials.username, ADMIN_USER)
    pass_ok = bool(ADMIN_PASSWORD) and secrets.compare_digest(
        credentials.password, ADMIN_PASSWORD
    )
    if not (user_ok and pass_ok):
        raise HTTPException(
            status_code=401,
            detail="Admin login required",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


async def telegram_send(chat_id: int, text: str):
    if not BOT_TOKEN:
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(url, json={"chat_id": chat_id, "text": text})


async def clay_forward_order(order_text: str, language: str, order_id: int):
    if not CLAY_WEBHOOK_URL:
        logger.info("Clay webhook is not configured; order remains in the local order list.")
        return
    payload = {
        "source": "Telegram",
        "order_text": order_text[:5000],
        "language": language,
        "customer_ref": f"telegram-order-{order_id}",
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(CLAY_WEBHOOK_URL, json=payload)
        if response.is_success:
            logger.info("Order %s forwarded to the review workflow.", order_id)
        else:
            logger.warning("Clay webhook returned HTTP %s for order %s.", response.status_code, order_id)
    except Exception as exc:
        logger.warning("Clay forwarding failed for order %s (%s).", order_id, type(exc).__name__)


def detect_language(text: str, telegram_language: str = "") -> str:
    code = (telegram_language or "").lower().split("-")[0]
    value = text.lower()
    if any(ch in value for ch in "ңөү"):
        return "ky"
    if any(ch in value for ch in "ғқҳў"):
        return "uz"
    if any(word in value for word in ("привет", "здравствуйте", "нужно", "сделай", "документ", "пожалуйста", "спасибо")):
        return "ru"
    if any(word in value for word in ("salom", "kerak", "iltimos", "tayyorla", "hujjat", "menga", "uchun", "rahmat")):
        return "uz"
    if any(word in value for word in ("hello", "please", "need", "document", "thank", "convert", "create")):
        return "en"
    if any("а" <= ch <= "я" for ch in value):
        return "ru"
    if any("a" <= ch <= "z" for ch in value):
        return "uz"
    return code if code in {"ru", "uz", "ky", "en"} else "ru"


REPLIES = {
    "ru": {
        "welcome": "Здравствуйте! Добро пожаловать в Lux AI Agency. Напишите, какой документ вам нужен: Word, Excel или PDF. Например: «Нужно подготовить документ Word».",
        "accepted": "Ваш заказ принят! Администратор рассмотрит его. Спасибо.",
    },
    "uz": {
        "welcome": "Салом! Lux AI Agency'га хуш келибсиз. Word, Excel ёки PDF ҳужжат бўйича буюртмангизни ёзинг. Масалан: «Word ҳужжатини тайёрлаш керак».",
        "accepted": "Буюртмангиз қабул қилинди! Администратор кўриб чиқади. Раҳмат.",
    },
    "ky": {
        "welcome": "Саламатсызбы! Lux AI Agency'ге кош келиңиз. Word, Excel же PDF документ боюнча буйрутмаңызды жазыңыз. Мисалы: «Word документин даярдоо керек».",
        "accepted": "Буйрутмаңыз кабыл алынды! Администратор карап чыгат. Рахмат.",
    },
    "en": {
        "welcome": "Hello! Welcome to Lux AI Agency. Please describe your Word, Excel, or PDF document request. For example: “I need a Word document prepared.”",
        "accepted": "Your request has been received! An administrator will review it. Thank you.",
    },
}

@app.get("/", response_class=HTMLResponse)
async def home():
    return """
    <!doctype html><html lang="uz"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Lux AI Agency</title>
    <style>
    *{box-sizing:border-box}body{margin:0;background:#f4f6fb;color:#182033;
    font:16px system-ui,-apple-system,Segoe UI,sans-serif}
    header{background:#111827;color:white;padding:24px 18px}
    main{max-width:900px;margin:22px auto;padding:0 14px}
    .card{background:white;border-radius:16px;padding:20px;margin:14px 0;
    box-shadow:0 4px 18px #1720330c}
    h1{font-size:24px;margin:0 0 6px}h2{font-size:18px;margin:0 0 12px}
    .muted{color:#667085}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
    .number{font-size:28px;font-weight:700}a{color:#2563eb}
    @media(max-width:560px){.grid{grid-template-columns:1fr}}
    </style></head><body><header><h1>Lux AI Agency</h1>
    <div>Ҳужжат хизматлари ва буюртмалар бошқаруви</div></header>
    <main><section class="card"><h2>Хуш келибсиз!</h2>
    <p class="muted">Тизим ишлаяпти. Telegram бот улангандан кейин мижозлар
    буюртмаларини шу ерга юбориши мумкин.</p></section>
    <section class="grid">
    <div class="card"><div class="muted">Тизим ҳолати</div><div class="number">Online</div></div>
    <div class="card"><div class="muted">Хизматлар</div><div class="number">Word · Excel · PDF</div></div>
    <div class="card"><div class="muted">Бошқарув</div><div class="number"><a href="/admin">Кириш</a></div></div>
    </section><section class="card"><h2>Буюртма бериш</h2>
    <p>Telegram бот: <a href="https://t.me/LuxAIAgencyBot">@LuxAIAgencyBot</a></p>
    <p class="muted">Админ панели логин ва парол билан ҳимояланган.</p>
    </section></main></body></html>
    """


@app.get("/health")
async def health():
    return {"status": "ok", "app": APP_NAME, "telegram_configured": bool(BOT_TOKEN)}


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    if WEBHOOK_SECRET:
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not secrets.compare_digest(supplied, WEBHOOK_SECRET):
            raise HTTPException(status_code=403, detail="Invalid webhook secret")

    update = await request.json()
    message = update.get("message") or update.get("edited_message")
    if not message or not message.get("text"):
        return {"ok": True}

    chat = message.get("chat", {})
    sender = message.get("from", {})
    chat_id = chat.get("id")
    text = message["text"].strip()
    if not chat_id:
        return {"ok": True}

    language = detect_language(text, sender.get("language_code", ""))
    if text.startswith("/start") or text.startswith("/help"):
        await telegram_send(chat_id, REPLIES[language]["welcome"])
        return {"ok": True}

    name = " ".join(
        part for part in [sender.get("first_name", ""), sender.get("last_name", "")]
        if part
    ) or "Telegram мижоз"
    with db() as conn:
        cursor = conn.execute(
            """INSERT INTO orders
            (telegram_id, customer_name, message, language, status, created_at)
            VALUES (?, ?, ?, ?, 'new', ?)""",
            (
                str(sender.get("id", "")),
                name,
                text[:5000],
                language,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        order_id = cursor.lastrowid
    await clay_forward_order(text, language, order_id)
    await telegram_send(chat_id, REPLIES[language]["accepted"])
    return {"ok": True}


@app.get("/admin", response_class=HTMLResponse)
async def admin_page(_: str = Depends(require_admin)):
    return """
    <!doctype html><html lang="uz"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Lux AI Agency — Admin</title>
    <style>
    body{font:15px system-ui;background:#f4f6fb;margin:0;color:#182033}
    main{max-width:1000px;margin:24px auto;padding:0 14px}
    .card{background:white;padding:18px;border-radius:14px;margin-bottom:14px}
    .stats{display:flex;gap:12px;flex-wrap:wrap}.stat{flex:1;min-width:130px}
    .n{font-size:26px;font-weight:700}table{width:100%;border-collapse:collapse}
    th,td{text-align:left;padding:10px;border-bottom:1px solid #eee;vertical-align:top}
    .scroll{overflow:auto}button{padding:8px 12px;border:0;border-radius:8px;background:#182033;color:white}
    </style></head><body><main><h1>Lux AI Agency — Бошқарув</h1>
    <div class="stats">
    <div class="card stat">Жами буюртмалар<div class="n" id="total">—</div></div>
    <div class="card stat">Янги буюртмалар<div class="n" id="new">—</div></div>
    <div class="card stat">Бажарилган<div class="n" id="done">—</div></div>
    </div><section class="card"><button onclick="loadOrders()">Янгилаш</button>
    <h2>Буюртмалар</h2><div class="scroll"><table><thead><tr>
    <th>ID</th><th>Мижоз</th><th>Буюртма</th><th>Ҳолати</th><th>Сана</th><th>Бошқарув</th>
    </tr></thead><tbody id="rows"><tr><td colspan="5">Юкланмоқда...</td></tr></tbody></table></div>
    </section><p><a href="/">Асосий саҳифа</a></p></main>
    <script>
    async function loadOrders(){
      const r=await fetch('/admin/orders.json');
      if(!r.ok){document.getElementById('rows').innerHTML='<tr><td colspan="6">Маълумот олинмади</td></tr>';return}
      const d=await r.json();
      document.getElementById('total').textContent=d.total;
      document.getElementById('new').textContent=d.new;
      document.getElementById('done').textContent=d.done;
      document.getElementById('rows').innerHTML=d.orders.map(o=>
        '<tr><td>'+o.id+'</td><td>'+esc(o.customer_name)+'</td><td>'+esc(o.message)+
        '</td><td>'+esc(o.status)+'</td><td>'+esc(o.created_at)+'</td><td><button onclick="setStatus('+o.id+',\'approved\')">Тасдиқлаш</button> <button onclick="setStatus('+o.id+',\'rejected\')">Рад этиш</button> <button onclick="setStatus('+o.id+',\'done\')">Бажарилди</button></td></tr>'
      ).join('') || '<tr><td colspan="6">Ҳозирча буюртмалар йўқ</td></tr>';
    }
    async function setStatus(id,status){
      const r=await fetch('/admin/orders/'+id+'/status',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({status})});
      if(!r.ok){alert('Ҳолатни сақлаб бўлмади');return}
      await loadOrders();
    }
    function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
    loadOrders();
    </script></body></html>
    """


@app.get("/admin/orders.json")
async def admin_orders(_: str = Depends(require_admin)):
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM orders ORDER BY id DESC LIMIT 200"
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        new_count = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE status='new'"
        ).fetchone()[0]
        done_count = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE status='done'"
        ).fetchone()[0]
    return JSONResponse({
        "total": total,
        "new": new_count,
        "done": done_count,
        "orders": [dict(row) for row in rows],
    })


@app.post("/admin/orders/{order_id}/status")
async def update_order_status(order_id: int, request: Request, _: str = Depends(require_admin)):
    data = await request.json()
    status = data.get("status") if isinstance(data, dict) else None
    if status not in {"approved", "rejected", "in_progress", "done"}:
        raise HTTPException(status_code=400, detail="Invalid order status")
    with db() as conn:
        cursor = conn.execute(
            "UPDATE orders SET status=? WHERE id=?",
            (status, order_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Order not found")
    return {"ok": True, "order_id": order_id, "status": status}
