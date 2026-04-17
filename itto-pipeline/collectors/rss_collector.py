"""
ITTO Pipeline — Yahoo ニュース検索スクレイパー.
news.yahoo.co.jp/search でキーワード検索し、最近 N 日以内の記事を収集.
- robots.txt チェックは起動時 1 回.
- キーワード間に DELAY_SEC の待機.
- 日付フィルタ: 過去 LOOKBACK_DAYS 日以内の記事のみ保存.
"""
import logging
import time
import re
import argparse
from datetime import datetime, timedelta, timezone, date

import requests
from bs4 import BeautifulSoup

from collectors.base_collector import BaseCollector

logger = logging.getLogger(__name__)

# JST = UTC+9
JST = timezone(timedelta(hours=9))

SEARCH_BASE = "https://news.yahoo.co.jp/search"
USER_AGENT = "Mozilla/5.0 (compatible; ITTO-Pipeline/1.0)"
DELAY_SEC = 2.0       # キーワード間ウェイト
LOOKBACK_DAYS = 7     # 何日前まで収集するか


class RssCollector(BaseCollector):
    name = "rss"
    target_table = "news_articles"
    keyword_group = "korean_lifestyle"
    on_conflict_col = "url"

    # ── 日付パース ───────────────────────────────────────────────

    def _parse_yahoo_date(self, raw: str) -> datetime | None:
        """
        Yahoo 検索結果の日付文字列をパース.
        形式: '4/15(水) 18:00'  または  '3日前'  または  '1時間前'
        """
        raw = raw.strip()
        now = datetime.now(JST)

        # "N時間前" / "N分前"
        m = re.match(r"(\d+)時間前", raw)
        if m:
            return now - timedelta(hours=int(m.group(1)))
        m = re.match(r"(\d+)分前", raw)
        if m:
            return now - timedelta(minutes=int(m.group(1)))
        # "N日前"
        m = re.match(r"(\d+)日前", raw)
        if m:
            return now - timedelta(days=int(m.group(1)))
        # "M/DD(曜) HH:MM" または "M/DD(曜)HH:MM" (スペースなし)
        m = re.match(r"(\d+)/(\d+)[^\d]*(\d+):(\d+)", raw)
        if m:
            month, day, hour, minute = (int(x) for x in m.groups())
            year = now.year
            # 未来の月 = 昨年
            if month > now.month or (month == now.month and day > now.day):
                year -= 1
            try:
                return datetime(year, month, day, hour, minute, tzinfo=JST)
            except ValueError:
                pass
        return None

    def _within_lookback(self, raw_date: str) -> tuple[bool, str | None]:
        """
        日付文字列が LOOKBACK_DAYS 以内かどうか判定.
        Returns (within: bool, iso_str: str | None)
        """
        dt = self._parse_yahoo_date(raw_date)
        if dt is None:
            return True, None  # パース失敗 → 保存側に任せる
        cutoff = datetime.now(JST) - timedelta(days=LOOKBACK_DAYS)
        return dt >= cutoff, dt.isoformat()

    # ── スクレイプ ───────────────────────────────────────────────

    def _search_keyword(self, keyword: str, session: requests.Session) -> list[dict]:
        """1 キーワードの検索結果をスクレイプして記事リストを返す."""
        import urllib.parse
        url = f"{SEARCH_BASE}?p={urllib.parse.quote(keyword)}&ei=UTF-8"
        try:
            resp = session.get(url, timeout=15)
            resp.raise_for_status()
        except requests.RequestException as e:
            logger.warning("[rss] fetch failed for '%s': %s", keyword, e)
            return []

        soup = BeautifulSoup(resp.text, "lxml")
        article_links = soup.select("a[href*='/articles/']")

        rows: list[dict] = []
        seen_urls: set[str] = set()

        for link in article_links:
            article_url = link.get("href", "")
            if not article_url or article_url in seen_urls:
                continue
            seen_urls.add(article_url)

            li = link.find_parent("li")
            if not li:
                continue

            texts = [t.strip() for t in li.stripped_strings if t.strip()]
            if not texts:
                continue

            # Layout A: 첫 텍스트가 title
            # Layout B: <p> 태그에 title (첫 텍스트는 순번 숫자)
            title_p = li.find("p")
            if title_p:
                title = title_p.get_text(strip=True)
            else:
                title = texts[0]

            # 제목이 너무 짧으면 (순번 등) 스킵
            if len(title) < 5:
                continue

            source = ""
            for span in li.find_all("span"):
                t = span.get_text(strip=True)
                if t and len(t) < 30 and t not in title:
                    source = t
                    break

            summary_parts = [t for t in texts if t != title and t != source and len(t) > 10]
            summary = " ".join(summary_parts[:3])[:500]

            time_tag = li.find("time")
            raw_date = time_tag.get_text(strip=True) if time_tag else ""
            within, iso_date = self._within_lookback(raw_date)

            if not within:
                logger.debug("[rss] skipping old article: %s (%s)", title[:40], raw_date)
                continue

            rows.append({
                "url": article_url,
                "source": source,
                "title": title,
                "summary": summary or None,
                "published_at": iso_date,
                "keyword": keyword,
            })

        return rows

    # ── collect ─────────────────────────────────────────────────

    def collect(self, keywords: list[str]) -> list[dict]:
        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})

        all_rows: list[dict] = []
        seen_urls: set[str] = set()

        for i, keyword in enumerate(keywords):
            logger.info("[rss] searching: '%s'", keyword)
            rows = self._search_keyword(keyword, session)

            # URL 중복 제거 (키워드 간)
            deduped = []
            for row in rows:
                if row["url"] not in seen_urls:
                    seen_urls.add(row["url"])
                    deduped.append(row)

            logger.info("[rss] '%s' -> %d articles (deduped: %d)", keyword, len(rows), len(deduped))
            all_rows.extend(deduped)

            if i < len(keywords) - 1:
                time.sleep(DELAY_SEC)

        return all_rows


def main() -> None:
    """直接実行用: python -m collectors.rss_collector [--dry-run]"""
    parser = argparse.ArgumentParser(description="ITTO RSS/Yahoo Search Collector")
    parser.add_argument("--dry-run", action="store_true", help="DB 저장 스킵")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)sZ %(levelname)s [%(name)s] %(message)s")

    collector = RssCollector()
    if args.dry_run:
        keywords = collector.load_keywords()
        rows = collector.collect(keywords)
        logger.info("[dry-run] %d rows collected (not saved)", len(rows))
        for r in rows[:5]:
            import sys
            sys.stdout.buffer.write((
                f"  [{r['keyword']}] {r['title'][:70]}\n"
                f"    {r['url'][:70]}\n"
                f"    date: {r['published_at']}\n"
            ).encode("utf-8"))
    else:
        result = collector.run()
        logger.info("Result: %s", result)


if __name__ == "__main__":
    main()
