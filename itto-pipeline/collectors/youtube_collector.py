"""
ITTO Pipeline — YouTube 動画収集器.
Fernet 暗号化 API キーを DB から読み込み、ローテーション管理.
429 / quotaExceeded → 該当キーを is_active=FALSE にして次のキーへ.
全キー消耗時 → RuntimeError + Slack ERROR.
"""
import logging

from cryptography.fernet import Fernet
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from collectors.base_collector import BaseCollector
from config import settings

logger = logging.getLogger(__name__)


class YouTubeCollector(BaseCollector):
    name = "youtube"
    target_table = "youtube_videos"
    keyword_group = "korean_lifestyle"
    on_conflict_col = "video_id"

    SEARCH_QUOTA = 100   # search.list 당 쿼터 단위
    VIDEOS_QUOTA = 1     # videos.list 당 쿼터 단위
    MAX_RESULTS = 10

    # ── キー管理 ──────────────────────────────────────────────────

    def _load_keys(self) -> list[dict]:
        """is_active=TRUE かつ used_today ASC でキーを取得."""
        from db.client import get_client
        resp = (
            get_client()
            .table("youtube_api_keys")
            .select("*")
            .eq("is_active", True)
            .order("used_today")
            .execute()
        )
        return resp.data

    def _decrypt(self, encrypted_key: str) -> str:
        """Fernet 復号."""
        f = Fernet(settings.YOUTUBE_KEY_ENCRYPTION_KEY.encode())
        return f.decrypt(encrypted_key.encode()).decode()

    def _mark_exhausted(self, key_id: int, reason: str) -> None:
        """キーを is_active=FALSE に更新し Slack アラート."""
        from db.client import get_client
        get_client().table("youtube_api_keys").update(
            {"is_active": False, "last_error": reason[:500]}
        ).eq("id", key_id).execute()
        logger.warning("[youtube] key_id=%d exhausted: %s", key_id, reason)
        self.alerter.youtube_quota_exhausted(f"key_id={key_id}")

    def _increment_usage(self, key_id: int, used_today: int, delta: int) -> None:
        """used_today を加算."""
        from db.client import get_client
        get_client().table("youtube_api_keys").update(
            {"used_today": used_today + delta}
        ).eq("id", key_id).execute()

    # ── データ変換 ────────────────────────────────────────────────

    def _to_rows(self, detail_response: dict, keyword: str) -> list[dict]:
        rows = []
        for item in detail_response.get("items", []):
            snippet = item.get("snippet", {})
            stats = item.get("statistics", {})
            rows.append(
                {
                    "video_id": item["id"],
                    "channel_id": snippet.get("channelId"),
                    "title": snippet.get("title"),
                    "description": (snippet.get("description") or "")[:500],
                    "views": int(stats.get("viewCount", 0) or 0),
                    "likes": int(stats.get("likeCount", 0) or 0),
                    "comments": int(stats.get("commentCount", 0) or 0),
                    "published_at": snippet.get("publishedAt"),
                    "keyword": keyword,
                }
            )
        return rows

    # ── collect ──────────────────────────────────────────────────

    def collect(self, keywords: list[str]) -> list[dict]:
        keys = self._load_keys()
        if not keys:
            raise RuntimeError("No active YouTube API keys available")

        rows: list[dict] = []
        key_idx = 0

        for kw in keywords:
            if key_idx >= len(keys):
                raise RuntimeError("All YouTube API keys exhausted")

            while key_idx < len(keys):
                key_row = keys[key_idx]
                try:
                    yt = build(
                        "youtube",
                        "v3",
                        developerKey=self._decrypt(key_row["encrypted_key"]),
                    )
                    # 検索
                    search_resp = (
                        yt.search()
                        .list(
                            q=kw,
                            part="id",
                            type="video",
                            maxResults=self.MAX_RESULTS,
                            regionCode="JP",
                            relevanceLanguage="ja",
                        )
                        .execute()
                    )
                    video_ids = [
                        i["id"]["videoId"]
                        for i in search_resp.get("items", [])
                        if i.get("id", {}).get("videoId")
                    ]

                    if not video_ids:
                        logger.info("[youtube] no videos for kw=%s", kw)
                        break

                    # 詳細
                    detail_resp = (
                        yt.videos()
                        .list(id=",".join(video_ids), part="snippet,statistics")
                        .execute()
                    )
                    rows.extend(self._to_rows(detail_resp, kw))

                    # クォータ消費を記録
                    delta = self.SEARCH_QUOTA + self.VIDEOS_QUOTA
                    self._increment_usage(key_row["id"], key_row["used_today"], delta)
                    break  # このキーワードの処理完了 → 次のキーワードへ

                except HttpError as e:
                    status = e.resp.status
                    reason = str(e)
                    is_quota = status == 429 or "quotaExceeded" in reason or "rateLimitExceeded" in reason
                    if is_quota:
                        self._mark_exhausted(key_row["id"], reason)
                        key_idx += 1
                        continue
                    raise  # その他の HttpError は上位へ

        return rows


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="ITTO YouTube Collector")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    collector = YouTubeCollector()
    if args.dry_run:
        keywords = collector.load_keywords()
        rows = collector.collect(keywords)
        logger.info("[dry-run] %d rows collected", len(rows))
        import sys
        for r in rows[:3]:
            sys.stdout.buffer.write((str(r)[:200] + "\n").encode("utf-8", errors="replace"))
    else:
        result = collector.run()
        logger.info("Result: %s", result)


if __name__ == "__main__":
    main()
