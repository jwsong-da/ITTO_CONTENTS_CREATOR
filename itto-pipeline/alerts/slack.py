"""
ITTO Pipeline — Slack Incoming Webhook 알림.
silent fail 패턴: Slack 장애 시 로그만 남기고 파이프라인 계속 실행.
"""
import logging
import requests

logger = logging.getLogger(__name__)


class SlackAlerter:
    LEVELS = {
        "INFO": ":information_source:",
        "WARN": ":warning:",
        "ERROR": ":rotating_light:",
    }

    def __init__(self, webhook_url: str | None = None):
        if webhook_url:
            self.url = webhook_url
        else:
            from config import settings
            self.url = settings.SLACK_WEBHOOK_URL

    def send(
        self,
        level: str,
        title: str,
        message: str,
        fields: dict | None = None,
    ) -> bool:
        """
        Slack Webhook 메시지 전송 (1회 시도, 실패 시 False 반환).
        절대 예외를 던지지 않음 — pipeline 중단 방지.
        """
        if not self.url:
            logger.debug("SLACK_WEBHOOK_URL not set, skipping alert: %s", title)
            return False

        icon = self.LEVELS.get(level.upper(), ":bell:")
        payload: dict = {
            "text": f"{icon} *{title}*\n{message}",
        }
        if fields:
            payload["attachments"] = [
                {
                    "fields": [
                        {"title": k, "value": str(v), "short": True}
                        for k, v in fields.items()
                    ]
                }
            ]

        try:
            resp = requests.post(self.url, json=payload, timeout=5)
            if resp.status_code != 200:
                logger.warning(
                    "Slack webhook returned %s: %s", resp.status_code, resp.text[:200]
                )
                return False
            return True
        except Exception as e:
            logger.warning("Slack alert failed (silent): %s", e)
            return False

    # ── 편의 메서드 ──────────────────────────────────────────────

    def collector_failed(self, name: str, err: str) -> bool:
        return self.send(
            "ERROR",
            f"수집기 실패: {name}",
            err,
            fields={"collector": name},
        )

    def youtube_quota_exhausted(self, key_label: str) -> bool:
        return self.send(
            "WARN",
            "YouTube API 쿼터 소진",
            f"키 `{key_label}` 비활성화됨. 다음 키로 자동 전환.",
            fields={"key": key_label},
        )

    def apify_timeout(self, actor: str) -> bool:
        return self.send(
            "WARN",
            f"Apify 타임아웃: {actor}",
            "Actor 실행이 제한 시간 초과.",
        )

    def volume_below_threshold(
        self, collector: str, actual: int, threshold: int
    ) -> bool:
        return self.send(
            "WARN",
            f"수집량 임계값 미달: {collector}",
            f"수집 {actual}건 < 임계값 {threshold}건",
            fields={"collector": collector, "actual": actual, "threshold": threshold},
        )

    def admin_login_failed(self, ip: str, attempts: int) -> bool:
        return self.send(
            "WARN",
            "Admin 로그인 실패",
            f"IP `{ip}` — {attempts}회 연속 실패",
            fields={"ip": ip, "attempts": attempts},
        )
