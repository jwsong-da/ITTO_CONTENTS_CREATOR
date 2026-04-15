"""Admin 収集ログ閲覧ルーター."""
import logging
from fastapi import APIRouter, Request, Query
from fastapi.templating import Jinja2Templates
from db.client import get_client

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="admin/templates")
router = APIRouter()


@router.get("/")
async def list_logs(
    request: Request,
    collector: str = Query(""),
    status: str = Query(""),
):
    q = get_client().table("collection_logs").select("*").order("started_at", desc=True).limit(200)
    if collector:
        q = q.eq("collector", collector)
    if status:
        q = q.eq("status", status)
    resp = q.execute()
    return templates.TemplateResponse("logs.html", {"request": request, "logs": resp.data, "collector": collector, "status": status})


@router.get("/summary")
async def summary(request: Request):
    from datetime import datetime, timedelta, timezone
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    resp = get_client().table("collection_logs").select("collector,status,records_saved,records_skipped,started_at").gte("started_at", since).execute()
    # collector × date 集計
    summary_map: dict[str, dict] = {}
    for row in resp.data:
        key = f"{row['collector']}_{(row['started_at'] or '')[:10]}"
        if key not in summary_map:
            summary_map[key] = {"collector": row["collector"], "date": (row["started_at"] or "")[:10], "success": 0, "failed": 0, "saved": 0}
        if row["status"] == "success":
            summary_map[key]["success"] += 1
            summary_map[key]["saved"] += (row.get("records_saved") or 0)
        else:
            summary_map[key]["failed"] += 1
    return templates.TemplateResponse("logs.html", {"request": request, "summary": list(summary_map.values()), "logs": [], "collector": "", "status": ""})
