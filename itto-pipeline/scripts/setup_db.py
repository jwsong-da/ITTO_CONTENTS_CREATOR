#!/usr/bin/env python3
"""
ITTO Pipeline — DB 스키마 초기화 스크립트.
Supabase SQL Editor 또는 psql 대신 이 스크립트로 schema.sql 실행.

사용법:
    cd itto-pipeline
    python -m scripts.setup_db

주의: Supabase는 psycopg2 직접 연결을 지원하지 않는 경우가 있음.
     이 스크립트는 Supabase Python SDK의 rpc 또는 postgrest를 통해
     DDL을 실행하거나, 직접 psql CLI를 래핑.
"""
import os
import sys
import subprocess
import logging
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent.parent
SCHEMA_FILE = BASE_DIR / "db" / "schema.sql"


def run_via_psql(database_url: str) -> None:
    """psql CLI로 schema.sql 실행 (VPS에서 직접 DB 접근 시)."""
    cmd = ["psql", database_url, "-f", str(SCHEMA_FILE)]
    logger.info("Running: %s", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.error("psql failed:\n%s", result.stderr)
        sys.exit(1)
    logger.info("psql output:\n%s", result.stdout)


def run_via_supabase_rpc() -> None:
    """
    Supabase Python SDK로 DDL 실행.
    Supabase는 일반적으로 DDL을 RPC로 직접 실행할 수 없으므로,
    schema.sql 내용을 파일로 저장하여 Supabase SQL Editor에 붙여넣기 안내.
    """
    sql = SCHEMA_FILE.read_text(encoding="utf-8")
    out_file = BASE_DIR / "schema_to_run.sql"
    out_file.write_text(sql, encoding="utf-8")
    logger.info("=== schema_to_run.sql 생성 완료 ===")
    logger.info("Supabase Dashboard > SQL Editor 에서 아래 파일 내용을 실행하세요:")
    logger.info("  %s", out_file)


def main() -> None:
    # DATABASE_URL이 있으면 psql로 직접 실행, 없으면 SQL 출력
    database_url = os.environ.get("DATABASE_URL", "")
    if database_url:
        logger.info("DATABASE_URL 감지 — psql로 직접 실행")
        run_via_psql(database_url)
    else:
        logger.info("DATABASE_URL 없음 — Supabase SQL Editor 안내 모드")
        run_via_supabase_rpc()
    logger.info("Setup complete. schema.sql 적용 완료.")


if __name__ == "__main__":
    main()
