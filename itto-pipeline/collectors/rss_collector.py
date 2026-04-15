"""
ITTO Pipeline — RSS ニュース収集器.
feedparser で複数フィードを巡回し、キーワードマッチ記事を news_articles に保存.
"""
import logging
from datetime import datetime, timezone

import feedparser
from dateutil import parser as dateutil_parser

from collectors.base_collector import BaseCollector

logger = logging.getLogger(__name__)


class RssCollector(BaseCollector):
    name = "rss"
    target_table = "news_articles"
    keyword_group = "japan_female"
    on_conflict_col = "url"

    FEEDS: list[str] = [
        "https://news.yahoo.co.jp/rss/topics/entertainment.xml",
        "https://www.oricon.co.jp/rss/news/",
        "https://www.cinra.net/feed",
        "https://realsound.jp/feed",
        "https://www.billboard-japan.com/d_news/rss/",
    ]

    # ── ヘルパー ────────────────────────────────────────────────

    def _parse_date(self, entry: dict) -> str | None:
        """feedparser エントリから ISO8601 文字列を取得."""
        if hasattr(entry, "published_parsed") and entry.published_parsed:
            dt = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
            return dt.isoformat()
        raw = entry.get("published") or entry.get("updated") or ""
        if raw:
            try:
                return dateutil_parser.parse(raw).isoformat()
            except Exception:
                pass
        return None

    def _matched_keyword(self, entry: dict, keywords: list[str]) -> str:
        """最初にマッチしたキーワードを返す."""
        text = f"{entry.get('title', '')} {entry.get('summary', '')}"
        for kw in keywords:
            if kw in text:
                return kw
        return keywords[0] if keywords else ""

    # ── collect ─────────────────────────────────────────────────

    def collect(self, keywords: list[str]) -> list[dict]:
        rows: list[dict] = []
        for feed_url in self.FEEDS:
            try:
                parsed = feedparser.parse(feed_url)
                if parsed.bozo:
                    logger.warning("Feed parse error (%s): %s", feed_url, parsed.bozo_exception)
                for entry in parsed.entries:
                    title = entry.get("title", "")
                    summary = entry.get("summary", "")
                    if not any(kw in title or kw in summary for kw in keywords):
                        continue
                    link = entry.get("link", "")
                    if not link:
                        continue
                    rows.append(
                        {
                            "url": link,
                            "source": parsed.feed.get("title", feed_url),
                            "title": title,
                            "summary": summary[:500] if summary else None,
                            "published_at": self._parse_date(entry),
                            "keyword": self._matched_keyword(entry, keywords),
                        }
                    )
            except Exception as e:
                logger.warning("Feed fetch failed (%s): %s", feed_url, e)
                # 1フィード失敗でも残りのフィードを継続
        return rows


def main() -> None:
    """直接実行用エントリポイント: python -m collectors.rss_collector"""
    import argparse

    parser = argparse.ArgumentParser(description="ITTO RSS Collector")
    parser.add_argument("--dry-run", action="store_true", help="DB書込みをスキップ")
    args = parser.parse_args()

    collector = RssCollector()
    if args.dry_run:
        keywords = collector.load_keywords()
        rows = collector.collect(keywords)
        logger.info("[dry-run] %d rows collected (not saved)", len(rows))
        for r in rows[:3]:
            print(r)
    else:
        result = collector.run()
        logger.info("Result: %s", result)


if __name__ == "__main__":
    main()
