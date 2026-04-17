"""
ITTO Pipeline — Instagram 投稿収集器 (Apify).
ハッシュタグベース収集. handle ベースは private/blocked が多いため非推奨.
キーワードは "#韓国グルメ" 形式のハッシュタグとして渡す.
"""
import logging

from apify_client import ApifyClient

from collectors.base_collector import BaseCollector
from config import settings

logger = logging.getLogger(__name__)

APIFY_TIMEOUT_SECS = 300
MAX_ITEMS_PER_TAG = 30


class InstagramCollector(BaseCollector):
    name = "instagram"
    target_table = "instagram_posts"
    keyword_group = "korean_lifestyle"
    on_conflict_col = "post_id"

    def _to_hashtag(self, keyword: str) -> str:
        """キーワードをハッシュタグ形式に変換 (#除去)."""
        return keyword.lstrip("#")

    def _is_valid_hashtag(self, tag: str) -> bool:
        """Apify Instagram actor が受け付けるハッシュタグか検証.
        禁止文字: ! ? . , : ; - + = * & % $ # @ / ~ ^ | < > ( ) [ ] { } " ' ` スペース
        """
        import re
        return bool(re.match(r'^[^!?.,:;\-+=*&%$#@/~^|<>()\[\]{}"\'`\s]+$', tag))

    def collect(self, keywords: list[str]) -> list[dict]:
        client = ApifyClient(settings.APIFY_TOKEN)
        rows: list[dict] = []

        all_tags = [self._to_hashtag(kw) for kw in keywords]
        hashtags = [t for t in all_tags if self._is_valid_hashtag(t)]
        skipped = [t for t in all_tags if not self._is_valid_hashtag(t)]
        if skipped:
            logger.warning("[instagram] skipping invalid hashtags: %s", skipped)

        try:
            run_input = {
                "hashtags": hashtags,
                "resultsLimit": MAX_ITEMS_PER_TAG,
                "addParentData": False,
            }
            run = client.actor(settings.APIFY_IG_ACTOR_ID).call(
                run_input=run_input, wait_secs=APIFY_TIMEOUT_SECS
            )
            if not run or run.get("status") != "SUCCEEDED":
                logger.warning("[instagram] actor timeout/failed")
                self.alerter.apify_timeout("instagram_collector")
                return []

            for item in client.dataset(run["defaultDatasetId"]).iterate_items():
                # ハッシュタグとキーワードを対応付け
                item_tags = [t.lower() for t in (item.get("hashtags") or [])]
                matched_kw = next(
                    (kw for kw in keywords if self._to_hashtag(kw).lower() in item_tags),
                    keywords[0] if keywords else "",
                )
                rows.append(
                    {
                        "post_id": str(item.get("id", item.get("shortCode", ""))),
                        "author": item.get("ownerUsername"),
                        "caption": (item.get("caption") or "")[:1000],
                        "likes": int(item.get("likesCount", 0) or 0),
                        "comments": int(item.get("commentsCount", 0) or 0),
                        "url": item.get("url"),
                        "media_type": item.get("type", "image"),
                        "posted_at": item.get("timestamp"),
                        "keyword": matched_kw,
                    }
                )
        except Exception as e:
            logger.warning("[instagram] error: %s", e)

        return rows


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="ITTO Instagram Collector")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    collector = InstagramCollector()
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
