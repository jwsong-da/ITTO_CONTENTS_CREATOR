#!/usr/bin/env python3
"""
ITTO Pipeline — YouTube API 쿼터 일일 리셋 스크립트.
Google 쿼터 리셋: 태평양 자정(PT/UTC-8) = JST 16:00~17:00.
cron: 매일 16:00 JST

동작:
- used_today=0, last_reset_at=now(), is_active=TRUE 일괄 복구.
- last_error 가 quotaExceeded 이외인 키는 수동 확인 대기 (is_active 유지 False).
"""
import logging
import sys
from datetime import datetime, timezone

sys.path.insert(0, __import__("pathlib").Path(__file__).parent.parent.__str__())

from db.client import get_client
from alerts.slack import SlackAlerter

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

QUOTA_RESET_REASONS = {"quotaExceeded", "rateLimitExceeded", "dailyLimitExceeded"}


def main() -> None:
    alerter = SlackAlerter()
    client = get_client()
    now = datetime.now(timezone.utc).isoformat()

    # 전체 키 조회
    resp = client.table("youtube_api_keys").select("*").execute()
    all_keys = resp.data

    reset_count = 0
    skip_count = 0

    for key in all_keys:
        last_error = (key.get("last_error") or "").lower()
        is_quota_error = any(r.lower() in last_error for r in QUOTA_RESET_REASONS)
        was_inactive = not key["is_active"]

        if was_inactive and not is_quota_error and last_error:
            # quota 이외의 오류로 비활성화된 키는 자동 복구 불가
            logger.warning(
                "key_id=%d skipped (non-quota error): %s", key["id"], key["last_error"]
            )
            skip_count += 1
            continue

        # 쿼터 리셋
        client.table("youtube_api_keys").update(
            {
                "used_today": 0,
                "last_reset_at": now,
                "is_active": True,
                "last_error": None,
            }
        ).eq("id", key["id"]).execute()
        reset_count += 1
        logger.info("key_id=%d reset (was_inactive=%s)", key["id"], was_inactive)

    msg = f"YouTube quota reset: {reset_count}개 복구, {skip_count}개 수동 확인 필요"
    logger.info(msg)
    alerter.send("INFO", "YouTube Quota Reset", msg, fields={"reset": reset_count, "skip": skip_count})


if __name__ == "__main__":
    main()
