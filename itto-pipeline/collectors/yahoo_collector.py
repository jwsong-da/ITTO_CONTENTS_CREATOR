"""
ITTO Pipeline — Yahoo!知恵袋 Q&A 収集器.
robots.txt 를 매 run마다 확인. rate-limit 2.5초 고정.
DOM 셀렉터는 클래스 상수로 분리 — UI 변경 시 이 클래스만 수정.

법무 주의: robots.txt 허용이어도 Yahoo ToS 확인 필요.
"""
import logging
import random
import time
import urllib.robotparser
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from collectors.base_collector import BaseCollector
from config import YAHOO_DELAY_SEC

logger = logging.getLogger(__name__)


class YahooChiebukuroCollector(BaseCollector):
    name = "yahoo"
    target_table = "yahoo_qa"
    keyword_group = "japan_female"
    on_conflict_col = "question_id"

    BASE = "https://chiebukuro.yahoo.co.jp"
    UA = "Mozilla/5.0 (compatible; ittoBot/0.1; +https://itto.example)"
    MAX_PAGES = 2

    # DOM セレクター（UI変更時はここだけ修正）
    SEL_LIST = "ul.ListSearchResults_root li, .js-questions-list li"
    SEL_TITLE = "h3, .js-question-title"
    SEL_CATEGORY = ".category, .js-category"
    SEL_QID_ATTR = "data-question-id"

    def _respect_robots(self) -> bool:
        """robots.txt を毎 run チェック."""
        try:
            rp = urllib.robotparser.RobotFileParser()
            rp.set_url(f"{self.BASE}/robots.txt")
            rp.read()
            allowed = rp.can_fetch(self.UA, f"{self.BASE}/search?p=test")
            if not allowed:
                logger.warning("robots.txt disallows crawl for UA: %s", self.UA)
            return allowed
        except Exception as e:
            logger.warning("robots.txt fetch failed: %s — defaulting to disallow", e)
            return False

    def _extract_qid(self, item) -> str | None:
        """質問IDを抽出 (data属性 → href fallback)."""
        qid = item.get(self.SEL_QID_ATTR)
        if qid:
            return str(qid)
        link = item.find("a", href=True)
        if link and "/question/" in link["href"]:
            return link["href"].split("/question/")[-1].split("?")[0]
        return None

    def _first_answer(self, qid: str) -> str | None:
        """質問詳細ページからベストアンサーを取得 (失敗時 None)."""
        try:
            url = f"{self.BASE}/question/{qid}"
            html = requests.get(
                url, headers={"User-Agent": self.UA}, timeout=15
            ).text
            soup = BeautifulSoup(html, "lxml")
            answer_el = soup.select_one(
                ".BestAnswer_best-answer-body, .js-best-answer-body"
            )
            return answer_el.get_text(strip=True)[:1000] if answer_el else None
        except Exception as e:
            logger.debug("answer fetch failed (qid=%s): %s", qid, e)
            return None

    def collect(self, keywords: list[str]) -> list[dict]:
        if not self._respect_robots():
            raise RuntimeError("robots.txt disallows Yahoo Chiebukuro crawl")

        rows: list[dict] = []
        for kw in keywords:
            for page in range(1, self.MAX_PAGES + 1):
                url = f"{self.BASE}/search?p={quote(kw)}&b={(page - 1) * 10 + 1}"
                try:
                    html = requests.get(
                        url, headers={"User-Agent": self.UA}, timeout=15
                    ).text
                except Exception as e:
                    logger.warning("Yahoo fetch failed (kw=%s page=%d): %s", kw, page, e)
                    break

                soup = BeautifulSoup(html, "lxml")
                items = soup.select(self.SEL_LIST)
                if not items:
                    logger.warning(
                        "No items found (kw=%s page=%d) — selector may need update", kw, page
                    )
                    self.alerter.collector_failed(
                        self.name, f"DOM selector returned 0 items for kw={kw}"
                    )
                    break

                for item in items:
                    qid = self._extract_qid(item)
                    if not qid:
                        continue
                    title_el = item.select_one(self.SEL_TITLE)
                    cat_el = item.select_one(self.SEL_CATEGORY)
                    rows.append(
                        {
                            "question_id": qid,
                            "question": title_el.get_text(strip=True) if title_el else "",
                            "answer": self._first_answer(qid),
                            "category": cat_el.get_text(strip=True) if cat_el else None,
                            "url": f"{self.BASE}/question/{qid}",
                            "keyword": kw,
                        }
                    )
                    # ±0.5秒のジッターを追加
                    jitter = random.uniform(-0.5, 0.5)
                    time.sleep(YAHOO_DELAY_SEC + jitter)

        return rows


def main() -> None:
    """python -m collectors.yahoo_collector"""
    import argparse

    parser = argparse.ArgumentParser(description="ITTO Yahoo Chiebukuro Collector")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    collector = YahooChiebukuroCollector()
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
