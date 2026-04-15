"""Admin キーワード管理ルーター."""
import logging
from fastapi import APIRouter, Request, Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from db.client import get_client

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="admin/templates")
router = APIRouter()


@router.get("/")
async def list_keywords(request: Request):
    resp = get_client().table("admin_keywords").select("*").order("group_name").order("priority", desc=True).execute()
    keywords = resp.data
    # グループ別に整理
    groups: dict[str, list] = {}
    for kw in keywords:
        groups.setdefault(kw["group_name"], []).append(kw)
    return templates.TemplateResponse("keywords.html", {"request": request, "groups": groups})


@router.post("/")
async def add_keyword(
    request: Request,
    group_name: str = Form(...),
    keyword: str = Form(...),
    priority: int = Form(0),
):
    get_client().table("admin_keywords").insert(
        {"group_name": group_name, "keyword": keyword, "priority": priority, "is_active": True}
    ).execute()
    return RedirectResponse("/keywords", status_code=303)


@router.post("/{kw_id}/toggle")
async def toggle_keyword(kw_id: int):
    resp = get_client().table("admin_keywords").select("is_active").eq("id", kw_id).execute()
    if resp.data:
        current = resp.data[0]["is_active"]
        get_client().table("admin_keywords").update({"is_active": not current}).eq("id", kw_id).execute()
    return RedirectResponse("/keywords", status_code=303)


@router.post("/{kw_id}/delete")
async def delete_keyword(kw_id: int):
    get_client().table("admin_keywords").update({"is_active": False}).eq("id", kw_id).execute()
    return RedirectResponse("/keywords", status_code=303)
