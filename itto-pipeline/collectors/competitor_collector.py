"""
ITTO Pipeline — 競合アカウント 投稿収集器 (Apify).
competitor グループのキーワードは "@handle" 形式で管理.
platform は admin_keywords.group_name サブグループで判定する想定.
暫定: "@ig_" プレフィックス → Instagram, それ以外 → X.
"""
import logging

from apify_client import ApifyClient

from collectors.base_collector import BaseCollector
from config import settings

logger = logging.getLogger(__name__)

APIFY_TIMEOUT_SECS = 300


class CompetitorCollector(BaseCollector):
    name = "competitor"
    target_table = "competitor_posts"
    keyword_group = "competitor"
    on_conflict_col = "platform,post_id"

    def _detect_platform(self, handle: str) -> str:
        """
        @ig_xxx → instagram, それ以外 → x.
        TODO: admin_keywords に platform カラム追加後はそちらを参照.
        """
        return "instagram" if handle.startswith("@ig_") else "x"

    def _run_actor(self, actor_id: str, run_input: dict) -> list[dict]:
        """Apify actor を実行し結果アイテムを返す. timeout 超過時は空リスト."""
        client = ApifyClient(settings.APIFY_TOKEN)
        run = client.actor(actor_id).call(
            run_input=run_input, wait_secs=APIFY_TIMEOUT_SECS
        )
        if not run or run.get("status") != "SUCCEEDED":
            return []
        return list(client.dataset(run["defaultDatasetId"]).iterate_items())

    def collect(self, handles: list[str]) -> list[dict]:
        rows: list[dict] = []
        for handle in handles:
            platform = self._detect_platform(handle)
            actor_id = (
                settings.APIFY_IG_ACTOR_ID
                if platform == "instagram"
                else settings.APIFY_X_ACTOR_ID
            )
            clean_handle = handle.lstrip("@").removeprefix("ig_")

            try:
                items = self._run_actor(
                    actor_id,
                    {"handles": [clean_handle], "limit": 20},
                )
                if not items:
                    logger.warning(
                        "[competitor] No results or timeout for handle=%s", handle
                    )
                    self.alerter.apify_timeout(f"competitor/{handle}")
                    continue

                for item in items:
                    rows.append(
                        {
                            "platform": platform,
                            "competitor_handle": handle,
                            "post_id": str(item.get("id", "")),
                            "content": item.get("text") or item.get("caption"),
                            "engagement": {
                                "likes": item.get("likes") or item.get("likeCount", 0),
                                "comments": item.get("comments") or item.get("commentsCount", 0),
                                "shares": item.get("retweets") or item.get("sharesCount", 0),
                            },
                            "posted_at": item.get("timestamp") or item.get("createdAt"),
                        }
                    )
            except Exception as e:
                logger.warning("[competitor] handle=%s error: %s", handle, e)

        return rows


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="ITTO Competitor Collector")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    collector = CompetitorCollector()
    if args.dry_run:
        keywords = collector.load_keywords()
        rows = collector.collect(keywords)
        logger.info("[dry-run] %d rows collected", len(rows))
        for r in rows[:3]:
            print(r)
    else:
        result = collector.run()
        logger.info("Result: %s", result)


if __name__ == "__main__":
    main()
