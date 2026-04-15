"""
ITTO Pipeline — 수집기 추상 베이스 클래스.
모든 수집기는 BaseCollector를 상속하고 collect() 를 구현.
run() 이 keyword 로드 → collect → upsert → log 전체 흐름 관리.
"""
import logging
from abc import ABC, abstractmethod
from datetime import datetime

logger = logging.getLogger(__name__)


class BaseCollector(ABC):
    """추상 수집기 베이스."""

    name: str = "base"                    # 수집기 식별자 (collection_logs.collector)
    target_table: str = ""               # Supabase 대상 테이블
    keyword_group: str = ""             # admin_keywords.group_name
    on_conflict_col: str = "post_id"    # upsert 충돌 컬럼

    def __init__(self) -> None:
        from alerts.slack import SlackAlerter
        self.alerter = SlackAlerter()
        self.saved: int = 0
        self.skipped: int = 0
        self.errors: list[str] = []

    # ── 키워드 로드 ─────────────────────────────────────────────

    def load_keywords(self) -> list[str]:
        """
        admin_keywords DB → 실패 시 config.FALLBACK_KEYWORDS.
        빈 결과도 fallback으로 처리.
        """
        from db.client import fetch_active_keywords
        from config import FALLBACK_KEYWORDS

        try:
            kws = fetch_active_keywords(self.keyword_group)
            if kws:
                return kws
            logger.warning(
                "[%s] admin_keywords empty for group '%s', using fallback",
                self.name,
                self.keyword_group,
            )
        except Exception as e:
            logger.warning(
                "[%s] admin_keywords fetch failed: %s — using fallback", self.name, e
            )
        return FALLBACK_KEYWORDS.get(self.keyword_group, [])

    # ── DB 저장 ──────────────────────────────────────────────────

    def save_to_db(self, records: list[dict]) -> None:
        """upsert 호출 후 saved/skipped 카운터 업데이트."""
        if not records:
            return
        from db.client import upsert

        s, k = upsert(self.target_table, records, on_conflict=self.on_conflict_col)
        self.saved += s
        self.skipped += k

    # ── 실행 로그 ────────────────────────────────────────────────

    def log_run(
        self,
        status: str,
        started_at: datetime,
        ended_at: datetime,
        error: str | None = None,
    ) -> None:
        """collection_logs 테이블에 실행 기록 저장."""
        from db.client import insert_log

        insert_log(
            {
                "collector": self.name,
                "status": status,
                "records_saved": self.saved,
                "records_skipped": self.skipped,
                "error_message": error,
                "started_at": started_at.isoformat(),
                "ended_at": ended_at.isoformat(),
                "duration_sec": int((ended_at - started_at).total_seconds()),
            }
        )

    # ── 추상 메서드 ──────────────────────────────────────────────

    @abstractmethod
    def collect(self, keywords: list[str]) -> list[dict]:
        """
        키워드 목록을 받아 수집된 row dict 리스트 반환.
        DB 저장은 하지 않음 — run()이 담당.
        예외 발생 시 run()이 상위에서 처리.
        """

    # ── 실행 진입점 ──────────────────────────────────────────────

    def run(self) -> dict:
        """
        수집 전체 흐름 실행:
        1. 키워드 로드
        2. collect() 호출
        3. DB 저장
        4. 로그 기록
        5. 오류 시 Slack 알림

        collect()가 빈 리스트 반환 → success, saved=0 (정상)
        volume 임계값 경고는 weekly healthcheck에서 별도 처리.

        Returns:
            {"status": "success"|"failed", "saved": int, "skipped": int}
        """
        started = datetime.utcnow()
        status, err = "success", None

        try:
            kws = self.load_keywords()
            logger.info("[%s] Starting collection with %d keywords", self.name, len(kws))
            records = self.collect(kws)
            logger.info("[%s] Collected %d records", self.name, len(records))
            self.save_to_db(records)
        except Exception as e:
            status = "failed"
            err = str(e)
            logger.exception("[%s] Collection failed", self.name)
            self.alerter.collector_failed(self.name, err)
        finally:
            ended = datetime.utcnow()
            try:
                self.log_run(status, started, ended, err)
            except Exception as log_err:
                logger.error("[%s] Failed to write collection_log: %s", self.name, log_err)

        return {"status": status, "saved": self.saved, "skipped": self.skipped}
