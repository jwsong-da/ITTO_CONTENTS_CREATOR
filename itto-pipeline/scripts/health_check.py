#!/usr/bin/env python3
"""
ITTO Pipeline — 일일 헬스체크 스크립트.
직전 24h collection_logs 에서 collector별 성공률/saved 집계.
POC 임계값 미달 시 Slack WARN.
cron: 매일 08:00 JST
"""
import logging
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, __import__("pathlib").Path(__file__).parent.parent.__str__())

from config import POC_THRESHOLDS
from db.client import get_client
from alerts.slack import SlackAlerter

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

COLLECTOR_THRESHOLD_MAP = {
    "x": POC_THRESHOLDS["x_weekly"] // 7,           # 일일 환산 (weekly/7)
    "instagram": POC_THRESHOLDS["instagram_weekly"] // 7,
    "rss": POC_THRESHOLDS["rss_weekly"] // 7,
    "yahoo": POC_THRESHOLDS["yahoo_weekly"] // 7,
    "youtube": POC_THRESHOLDS["youtube_weekly"] // 7,
}


def main() -> None:
    alerter = SlackAlerter()
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()

    resp = (
        get_client()
        .table("collection_logs")
        .select("collector,status,records_saved,records_skipped,duration_sec")
        .gte("started_at", since)
        .execute()
    )
    logs = resp.data

    # collector 별 집계
    summary: dict[str, dict] = {}
    for row in logs:
        name = row["collector"]
        if name not in summary:
            summary[name] = {"success": 0, "failed": 0, "total_saved": 0}
        if row["status"] == "success":
            summary[name]["success"] += 1
            summary[name]["total_saved"] += row.get("records_saved", 0) or 0
        else:
            summary[name]["failed"] += 1

    # 결과 출력 및 임계값 체크
    overall_ok = True
    lines = ["=== ITTO Health Check (last 24h) ==="]
    for collector, stats in summary.items():
        total_runs = stats["success"] + stats["failed"]
        success_rate = stats["success"] / total_runs * 100 if total_runs > 0 else 0
        threshold = COLLECTOR_THRESHOLD_MAP.get(collector, 0)
        saved = stats["total_saved"]
        status = "OK" if saved >= threshold else "LOW"
        if status == "LOW":
            overall_ok = False
        lines.append(
            f"  {collector}: {status} | runs={total_runs} success={success_rate:.0f}% saved={saved} threshold={threshold}"
        )
        if status == "LOW":
            alerter.volume_below_threshold(collector, saved, threshold)

    report = "\n".join(lines)
    logger.info(report)

    level = "INFO" if overall_ok else "WARN"
    alerter.send(level, "ITTO Daily Health Check", report)


if __name__ == "__main__":
    main()
