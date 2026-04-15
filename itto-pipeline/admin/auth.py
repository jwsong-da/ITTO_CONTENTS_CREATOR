"""
ITTO Pipeline — Admin 認証 + DB ベース rate-limit.
admin_login_attempts テーブル: 15分スライディングウィンドウ, 5回失敗でロック.
3回失敗時点で Slack アラート.
"""
import logging
from datetime import datetime, timezone, timedelta

import bcrypt
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from alerts.slack import SlackAlerter
from config import settings

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="admin/templates")

MAX_ATTEMPTS = 5
WINDOW_MINUTES = 15

router = APIRouter()


# ── DB ベース rate-limit ────────────────────────────────────────

def _is_locked(ip: str) -> bool:
    from db.client import get_client
    cutoff = (
        datetime.now(timezone.utc) - timedelta(minutes=WINDOW_MINUTES)
    ).isoformat()
    resp = (
        get_client()
        .table("admin_login_attempts")
        .select("attempts,window_started_at")
        .eq("ip", ip)
        .execute()
    )
    if not resp.data:
        return False
    row = resp.data[0]
    return row["window_started_at"] > cutoff and row["attempts"] >= MAX_ATTEMPTS


def _record_failure(ip: str) -> int:
    from db.client import get_client
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(minutes=WINDOW_MINUTES)).isoformat()

    resp = (
        get_client()
        .table("admin_login_attempts")
        .select("*")
        .eq("ip", ip)
        .execute()
    )
    if not resp.data or resp.data[0]["window_started_at"] < cutoff:
        # 初回、またはウィンドウ期限切れ → リセット
        get_client().table("admin_login_attempts").upsert(
            {
                "ip": ip,
                "attempts": 1,
                "window_started_at": now.isoformat(),
                "last_attempt_at": now.isoformat(),
            }
        ).execute()
        return 1

    count = resp.data[0]["attempts"] + 1
    get_client().table("admin_login_attempts").update(
        {"attempts": count, "last_attempt_at": now.isoformat()}
    ).eq("ip", ip).execute()
    return count


# ── ルーター ─────────────────────────────────────────────────────

@router.get("/login")
async def login_form(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})


@router.post("/login")
async def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    ip = request.client.host if request.client else "unknown"

    if _is_locked(ip):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again in 15 minutes.")

    # 認証
    ok = username == settings.ADMIN_USERNAME and bcrypt.checkpw(
        password.encode(), settings.ADMIN_PASSWORD_BCRYPT.encode()
    )
    if not ok:
        count = _record_failure(ip)
        logger.warning("Admin login failed: ip=%s attempts=%d", ip, count)
        if count >= 3:
            SlackAlerter().admin_login_failed(ip, count)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    request.session["user"] = username
    logger.info("Admin login success: ip=%s user=%s", ip, username)
    return RedirectResponse("/keywords", status_code=303)


@router.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


def require_login(request: Request):
    """依存性注入: 未ログイン時 401."""
    if not request.session.get("user"):
        raise HTTPException(status_code=401, detail="Not authenticated")
