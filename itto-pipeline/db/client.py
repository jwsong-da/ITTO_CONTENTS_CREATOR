"""
ITTO Pipeline — Supabase DB 클라이언트 래퍼.
chunked bulk upsert + per-record fallback (PostgREST 호환).
"""
import logging
from functools import lru_cache

from supabase import create_client, Client

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_client() -> Client:
    """싱글턴 Supabase 클라이언트 (프로세스 수명과 동일)."""
    from config import settings
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)


def upsert(
    table: str,
    rows: list[dict],
    on_conflict: str,
    chunk_size: int = 50,
) -> tuple[int, int]:
    """
    Chunked bulk upsert + per-record fallback.

    PostgREST 는 bulk upsert 중 일부 레코드 충돌 시 전체 롤백하므로,
    실패 청크는 레코드 단위로 재시도하여 성공 가능한 행만 저장.

    Returns:
        (saved, skipped) — 저장 성공 수, 스킵(중복/에러) 수.
    """
    if not rows:
        return 0, 0

    saved, skipped = 0, 0
    chunks = [rows[i : i + chunk_size] for i in range(0, len(rows), chunk_size)]

    for chunk in chunks:
        try:
            get_client().table(table).upsert(
                chunk, on_conflict=on_conflict
            ).execute()
            saved += len(chunk)
        except Exception as bulk_err:
            logger.warning(
                "bulk upsert failed (%s), switching to record-loop: %s",
                table,
                bulk_err,
            )
            for row in chunk:
                try:
                    get_client().table(table).upsert(
                        row, on_conflict=on_conflict
                    ).execute()
                    saved += 1
                except Exception as row_err:
                    logger.warning("upsert skip [%s]: %s | row=%s", table, row_err, row)
                    skipped += 1

    return saved, skipped


def fetch_active_keywords(group: str) -> list[str]:
    """admin_keywords 테이블에서 활성 키워드 조회 (priority DESC)."""
    resp = (
        get_client()
        .table("admin_keywords")
        .select("keyword")
        .eq("group_name", group)
        .eq("is_active", True)
        .order("priority", desc=True)
        .execute()
    )
    return [r["keyword"] for r in resp.data]


def insert_log(row: dict) -> None:
    """collection_logs 테이블에 수집 실행 기록 삽입."""
    try:
        get_client().table("collection_logs").insert(row).execute()
    except Exception as e:
        logger.error("Failed to insert collection_log: %s", e)
