"""Admin YouTube API キー管理ルーター."""
import logging
from cryptography.fernet import Fernet
from fastapi import APIRouter, Request, Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from db.client import get_client
from config import settings

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="admin/templates")
router = APIRouter()


def encrypt(plain: str) -> str:
    return Fernet(settings.YOUTUBE_KEY_ENCRYPTION_KEY.encode()).encrypt(plain.encode()).decode()


@router.get("/")
async def list_api_keys(request: Request):
    resp = get_client().table("youtube_api_keys").select("id,label,is_active,used_today,daily_quota,last_reset_at,last_error,key_version").order("id").execute()
    keys = resp.data
    # マスキング — encrypted_key は絶対に表示しない
    return templates.TemplateResponse("api_keys.html", {"request": request, "keys": keys})


@router.post("/")
async def add_api_key(
    request: Request,
    label: str = Form(...),
    plain_key: str = Form(...),
):
    encrypted = encrypt(plain_key)
    get_client().table("youtube_api_keys").insert(
        {"label": label, "encrypted_key": encrypted, "is_active": True}
    ).execute()
    return RedirectResponse("/api-keys", status_code=303)


@router.post("/{key_id}/activate")
async def activate_key(key_id: int):
    get_client().table("youtube_api_keys").update({"is_active": True, "last_error": None}).eq("id", key_id).execute()
    return RedirectResponse("/api-keys", status_code=303)


@router.post("/{key_id}/deactivate")
async def deactivate_key(key_id: int):
    get_client().table("youtube_api_keys").update({"is_active": False}).eq("id", key_id).execute()
    return RedirectResponse("/api-keys", status_code=303)


@router.post("/{key_id}/reset")
async def reset_quota(key_id: int):
    from datetime import datetime, timezone
    get_client().table("youtube_api_keys").update(
        {"used_today": 0, "last_reset_at": datetime.now(timezone.utc).isoformat()}
    ).eq("id", key_id).execute()
    return RedirectResponse("/api-keys", status_code=303)
