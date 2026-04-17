"""
ITTO Pipeline — X (旧Twitter) 投稿収集器 (Apify).
キーワードごとに最大50件収集. Apify actor タイムアウト 300秒.
"""
import logging

from apify_client import ApifyClient

from collectors.base_collector import BaseCollector
from config import settings

logger = logging.getLogger(__name__)

APIFY_TIMEOUT_SECS = 300
MAX_ITEMS_PER_KW = 50


class XCollector(BaseCollector):
    name = "x"
    target_table = "x_posts"
    keyword_group = "korean_lifestyle"
    on_conflict_col = "post_id"

    def collect(self, keywords: list[str]) -> list[dict]:
        client = ApifyClient(settings.APIFY_TOKEN)
        rows: list[dict] = []

        for kw in keywords:
            run_input = {
                "searchTerms": [kw],
                "lang": "ja",
                "maxItems": MAX_ITEMS_PER_KW,
                "sort": "Latest",
            }
            try:
                run = client.actor(settings.APIFY_X_ACTOR_ID).call(
                    run_input=run_input, wait_secs=APIFY_TIMEOUT_SECS
                )
                if not run or run.get("status") != "SUCCEEDED":
                    logger.warning("[x] actor timeout/failed for kw=%s", kw)
                    self.alerter.apify_timeout(f"x_collector/{kw}")
                    continue

                for item in client.dataset(run["defaultDatasetId"]).iterate_items():
                    # X 차단 응답 스킵
                    if item.get("noResults") or not item.get("id"):
                        logger.warning("[x] kw=%s: noResults or missing id — X may be blocking", kw)
                        continue
                    rows.append(
                        {
                            "post_id": str(item.get("id", "")),
                            "author": (item.get("author") or {}).get("userName"),
                            "content": item.get("text"),
                            "likes": int(item.get("likeCount", 0) or 0),
                            "retweets": int(item.get("retweetCount", 0) or 0),
                            "replies": int(item.get("replyCount", 0) or 0),
                            "url": item.get("url"),
                            "posted_at": item.get("createdAt"),
                            "keyword": kw,
                            "lang": item.get("lang"),
                        }
                    )
            except Exception as e:
                logger.warning("[x] kw=%s error: %s", kw, e)

        return rows


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="ITTO X Collector")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    collector = XCollector()
    if args.dry_run:
        keywords = collector.load_keywords()
        logger.info("[dry-run] keywords: %s", keywords)
        rows = collector.collect(keywords[:1])  # 1개만 테스트
        logger.info("[dry-run] %d rows collected", len(rows))
        import sys
        for r in rows[:3]:
            sys.stdout.buffer.write((str(r)[:200] + "\n").encode("utf-8", errors="replace"))
    else:
        result = collector.run()
        logger.info("Result: %s", result)


if __name__ == "__main__":
    main()
