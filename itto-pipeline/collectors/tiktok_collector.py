"""
ITTO Pipeline — TikTok 動画収集器 (Apify).
ハッシュタグベース収集. キャプション・エンゲージメント・ハッシュタグを取得.
X のような完全ブロックはないが、TikTok も随時対策を強化中.
noResults ガードを必ず入れること.
"""
import logging

from apify_client import ApifyClient

from collectors.base_collector import BaseCollector
from config import settings

logger = logging.getLogger(__name__)

APIFY_TIMEOUT_SECS = 300
MAX_ITEMS_PER_TAG = 30


class TikTokCollector(BaseCollector):
    name = "tiktok"
    target_table = "tiktok_posts"
    keyword_group = "tiktok_hashtags"
    on_conflict_col = "video_id"

    def _to_hashtag(self, keyword: str) -> str:
        """ハッシュタグの # を除去."""
        return keyword.lstrip("#")

    def collect(self, keywords: list[str]) -> list[dict]:
        client = ApifyClient(settings.APIFY_TOKEN)
        rows: list[dict] = []

        hashtags = [self._to_hashtag(kw) for kw in keywords]

        try:
            run_input = {
                "hashtags": hashtags,
                "resultsPerPage": MAX_ITEMS_PER_TAG,
                "maxPagesPerQuery": 1,
                "shouldDownloadCovers": False,
                "shouldDownloadVideos": False,
                "shouldDownloadSubtitles": False,
                "shouldDownloadSlideshowImages": False,
            }
            run = client.actor(settings.APIFY_TIKTOK_ACTOR_ID).call(
                run_input=run_input, wait_secs=APIFY_TIMEOUT_SECS
            )
            if not run or run.get("status") != "SUCCEEDED":
                logger.warning("[tiktok] actor timeout/failed")
                self.alerter.apify_timeout("tiktok_collector")
                return []

            for item in client.dataset(run["defaultDatasetId"]).iterate_items():
                # TikTok ブロック応答スキップ
                if item.get("noResults") or not item.get("id"):
                    logger.warning("[tiktok] noResults or missing id — TikTok may be blocking")
                    continue

                # ハッシュタグとキーワードを対応付け
                item_tags = [
                    t.get("name", "").lower()
                    for t in (item.get("hashtags") or [])
                    if isinstance(t, dict)
                ]
                matched_kw = next(
                    (kw for kw in keywords if self._to_hashtag(kw).lower() in item_tags),
                    keywords[0] if keywords else "",
                )

                # 投稿日時: createTime は Unix タイムスタンプ (秒)
                create_time = item.get("createTime")
                posted_at = None
                if create_time:
                    try:
                        from datetime import datetime, timezone
                        posted_at = datetime.fromtimestamp(
                            int(create_time), tz=timezone.utc
                        ).isoformat()
                    except (ValueError, TypeError):
                        posted_at = None

                rows.append(
                    {
                        "video_id": str(item.get("id", "")),
                        "author": (item.get("authorMeta") or {}).get("name"),
                        "caption": (item.get("text") or "")[:1000],
                        "views": int(item.get("playCount", 0) or 0),
                        "likes": int(item.get("diggCount", 0) or 0),
                        "comments_count": int(item.get("commentCount", 0) or 0),
                        "shares": int(item.get("shareCount", 0) or 0),
                        "url": item.get("webVideoUrl") or item.get("videoUrl"),
                        "posted_at": posted_at,
                        "keyword": matched_kw,
                    }
                )
        except Exception as e:
            logger.warning("[tiktok] error: %s", e)

        return rows


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="ITTO TikTok Collector")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    collector = TikTokCollector()
    if args.dry_run:
        keywords = collector.load_keywords()
        logger.info("[dry-run] keywords: %s", keywords)
        rows = collector.collect(keywords[:3])
        logger.info("[dry-run] %d rows collected", len(rows))
        import sys
        for r in rows[:3]:
            sys.stdout.buffer.write((str(r)[:200] + "\n").encode("utf-8", errors="replace"))
    else:
        result = collector.run()
        logger.info("Result: %s", result)


if __name__ == "__main__":
    main()
