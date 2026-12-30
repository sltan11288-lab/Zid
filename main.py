import base64
import hmac
import os
import sqlite3
from typing import Any, Dict

import httpx
from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI(title="Zid Webhook & OAuth Bridge")

ZID_CLIENT_ID = os.getenv("ZID_CLIENT_ID", "")
ZID_CLIENT_SECRET = os.getenv("ZID_CLIENT_SECRET", "")
ZID_REDIRECT_URI = os.getenv("ZID_REDIRECT_URI", "")
WEBHOOK_USER = os.getenv("WEBHOOK_USER", "")
WEBHOOK_PASS = os.getenv("WEBHOOK_PASS", "")
DB_PATH = os.getenv("DB_PATH", "/tmp/bridge.db")


def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_orders (
                order_id TEXT PRIMARY KEY,
                status TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS store_tokens (
                store_id TEXT PRIMARY KEY,
                access_token TEXT NOT NULL,
                authorization_token TEXT NOT NULL,
                refresh_token TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


init_db()


def verify_basic_auth(authorization: str | None) -> None:
    if not WEBHOOK_USER or not WEBHOOK_PASS:
        return
    if not authorization or not authorization.startswith("Basic "):
        raise HTTPException(status_code=401, detail="Missing Basic Auth")
    encoded = authorization.split(" ", 1)[1].strip()
    try:
        decoded = base64.b64decode(encoded).decode("utf-8")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid Basic Auth")
    if ":" not in decoded:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    user, password = decoded.split(":", 1)
    if not (
        hmac.compare_digest(user, WEBHOOK_USER)
        and hmac.compare_digest(password, WEBHOOK_PASS)
    ):
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/oauth/callback")
async def oauth_callback(code: str, store_id: str = "default") -> Dict[str, Any]:
    if not (ZID_CLIENT_ID and ZID_CLIENT_SECRET and ZID_REDIRECT_URI):
        raise HTTPException(status_code=500, detail="OAuth env vars not set")

    payload = {
        "grant_type": "authorization_code",
        "client_id": ZID_CLIENT_ID,
        "client_secret": ZID_CLIENT_SECRET,
        "redirect_uri": ZID_REDIRECT_URI,
        "code": code,
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post("https://oauth.zid.sa/oauth/token", data=payload)
        resp.raise_for_status()
        data = resp.json()

    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO store_tokens
            (store_id, access_token, authorization_token, refresh_token)
            VALUES (?, ?, ?, ?)
            """,
            (
                str(store_id),
                data.get("access_token", ""),
                data.get("Authorization", ""),
                data.get("refresh_token", ""),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {"status": "connected", "store_id": store_id}


@app.post("/webhooks/zid")
async def zid_webhook(
    request: Request,
    authorization: str | None = Header(default=None),
) -> Dict[str, Any]:
    verify_basic_auth(authorization)
    body = await request.json()

    order_id = str(body.get("id") or body.get("order_id") or "")
    payment_status = str(body.get("payment_status") or "").lower()

    if not order_id:
        return {"status": "ignored", "reason": "missing_order_id"}

    conn = sqlite3.connect(DB_PATH)
    try:
        exists = conn.execute(
            "SELECT 1 FROM processed_orders WHERE order_id = ?", (order_id,)
        ).fetchone()
        if exists:
            return {"status": "duplicate", "order_id": order_id}

        if payment_status not in {"paid", "captured"}:
            return {"status": "pending_payment", "order_id": order_id}

        # هنا اربط سحب الحساب المشترك من مخزونك أو API المورد وإرساله للعميل
        conn.execute(
            "INSERT INTO processed_orders (order_id, status) VALUES (?, ?)",
            (order_id, "queued"),
        )
        conn.commit()
    finally:
        conn.close()

    return {"status": "accepted", "order_id": order_id}
