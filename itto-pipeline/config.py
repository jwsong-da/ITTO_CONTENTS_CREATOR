"""
ITTO Pipeline — 전역 설정 및 환경변수 로더.
"""
import os
import logging
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR: Path = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")


def _require(key: str) -> str:
    """환경변수가 없으면 EnvironmentError 발생 (누락 키 목록 포함)."""
    val = os.environ.get(key, "").strip()
    if not val:
        raise EnvironmentError(f"Required environment variable not set: {key}")
    return val


class Settings:
    SUPABASE_URL: str = os.environ.get("SUPABASE_URL", "")
    SUPABASE_SERVICE_ROLE_KEY: str = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    APIFY_TOKEN: str = os.environ.get("APIFY_TOKEN", "")
    APIFY_X_ACTOR_ID: str = os.environ.get("APIFY_X_ACTOR_ID", "")
    APIFY_IG_ACTOR_ID: str = os.environ.get("APIFY_IG_ACTOR_ID", "")
    APIFY_TIKTOK_ACTOR_ID: str = os.environ.get("APIFY_TIKTOK_ACTOR_ID", "clockworks/free-tiktok-scraper")
    OPENAI_API_KEY: str = os.environ.get("OPENAI_API_KEY", "")
    SLACK_WEBHOOK_URL: str = os.environ.get("SLACK_WEBHOOK_URL", "")
    ADMIN_USERNAME: str = os.environ.get("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD_BCRYPT: str = os.environ.get("ADMIN_PASSWORD_BCRYPT", "")
    ADMIN_SECRET_KEY: str = os.environ.get("ADMIN_SECRET_KEY", "")
    YOUTUBE_KEY_ENCRYPTION_KEY: str = os.environ.get("YOUTUBE_KEY_ENCRYPTION_KEY", "")
    NOTION_TOKEN: str = os.environ.get("NOTION_TOKEN", "")
    NOTION_DATABASE_ID: str = os.environ.get("NOTION_DATABASE_ID", "")
    TIMEZONE: str = os.environ.get("TZ", "Asia/Tokyo")
    LOG_LEVEL: str = os.environ.get("LOG_LEVEL", "INFO")

    def validate_required(self) -> None:
        """운영 환경 시작 시 필수 키 일괄 검증."""
        missing = []
        required = [
            "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY",
            "SLACK_WEBHOOK_URL", "ADMIN_SECRET_KEY", "YOUTUBE_KEY_ENCRYPTION_KEY",
        ]
        for key in required:
            if not getattr(self, key, ""):
                missing.append(key)
        if missing:
            raise EnvironmentError(f"Missing required env vars: {', '.join(missing)}")


settings = Settings()

# 로깅 기본 설정
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%SZ",
)

# Fallback 키워드 (admin_keywords DB 접근 실패 시)
FALLBACK_KEYWORDS: dict[str, list[str]] = {
    "anchor": ["韓国人彼氏"],
    "korean_lifestyle": ["韓国グルメ", "韓国コスメ", "韓国ファッション", "韓流ドラマ", "K-POP", "韓国人彼氏"],
    "japan_female": ["恋愛", "片思い", "結婚", "婚活", "可愛い", "ダイエット", "美容"],
    "tiktok_hashtags": [
        "#韓国コスメ", "#韓国ファッション", "#韓国好きな人と繋がりたい",
        "#韓国カップル", "#韓国ライフスタイル", "#オルチャン",
        "#韓国旅行", "#推し活", "#한일커플",
    ],
    "competitor": ["@ittodayo", "@korea_trip_jp"],
}

# 임계값 (POC 기준; rolling_7d_utc 윈도우 기준)
POC_THRESHOLDS: dict[str, object] = {
    "window": "rolling_7d_utc",
    "x_weekly": 200,
    "instagram_weekly": 100,
    "rss_weekly": 30,
    "yahoo_weekly": 30,
    "youtube_weekly": 20,
}

# Rate limits
YAHOO_DELAY_SEC: float = 2.5
TRENDS_BATCH_SIZE: int = 5
TRENDS_BATCH_DELAY_SEC: float = 5.0
