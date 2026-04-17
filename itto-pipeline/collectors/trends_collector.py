"""
ITTO Pipeline — Google Trends 収集器 (pytrends).
- すべてのバッチに「韓国人彼氏」アンカーを含める (バッチ間スコア正規化).
- アンカースコア=0 → silent-fail とみなし RuntimeError で中断.
- 空の DataFrame → rate-limit/block とみなし RuntimeError で中断.
"""
import logging
import time
import argparse
from datetime import date

import pandas as pd
from pytrends.request import TrendReq

from collectors.base_collector import BaseCollector
from config import TRENDS_BATCH_SIZE, TRENDS_BATCH_DELAY_SEC

logger = logging.getLogger(__name__)


class TrendsCollector(BaseCollector):
    name = "trends"
    target_table = "trends"
    keyword_group = "korean_lifestyle"
    on_conflict_col = "keyword"          # DB unique: (keyword, collected_date)

    ANCHOR: str = "韓国人彼氏"
    REGION: str = "JP"
    TIMEFRAME: str = "now 7-d"

    # ── collect ─────────────────────────────────────────────────

    def collect(self, keywords: list[str]) -> list[dict]:
        pytrends = TrendReq(hl="ja-JP", tz=540, timeout=(10, 25))
        rows: list[dict] = []

        # アンカーを除いた残りキーワードをバッチ処理
        # バッチサイズ5: アンカー1 + 新規4
        batch_kws = [k for k in keywords if k != self.ANCHOR]

        for i in range(0, len(batch_kws), TRENDS_BATCH_SIZE - 1):
            batch = [self.ANCHOR] + batch_kws[i : i + TRENDS_BATCH_SIZE - 1]
            logger.info("[trends] batch %d: %s", i // (TRENDS_BATCH_SIZE - 1), batch)

            pytrends.build_payload(
                batch, cat=0, timeframe=self.TIMEFRAME, geo=self.REGION
            )
            df = pytrends.interest_over_time()

            # 空 DataFrame = rate-limit or block
            if df.empty:
                raise RuntimeError(
                    f"pytrends returned empty DataFrame for batch {batch}. "
                    "Likely rate-limited or Google endpoint changed."
                )

            # アンカー canary 検証
            if self.ANCHOR in df.columns and df[self.ANCHOR].mean() == 0:
                raise RuntimeError(
                    f"pytrends anchor canary fail: '{self.ANCHOR}' score=0 — "
                    "Google AJAX endpoint may have changed. "
                    "Check pytrends GitHub issues."
                )

            # 関連クエリ取得 (失敗してもスキップ)
            try:
                related = pytrends.related_queries()
            except Exception as e:
                logger.warning("[trends] related_queries failed: %s", e)
                related = {}

            for kw in batch:
                if kw not in df.columns:
                    logger.warning("[trends] keyword '%s' not in df columns", kw)
                    continue
                score = int(df[kw].mean())
                related_top = (
                    related.get(kw, {})
                    .get("top", pd.DataFrame())
                )
                related_list = (
                    related_top.to_dict(orient="records")
                    if isinstance(related_top, pd.DataFrame) and not related_top.empty
                    else []
                )
                rows.append(
                    {
                        "keyword": kw,
                        "region": self.REGION,
                        "score": score,
                        "related": related_list,
                        "collected_date": date.today().isoformat(),
                    }
                )

            time.sleep(TRENDS_BATCH_DELAY_SEC)

        return rows


def main() -> None:
    """直接実行用エントリポイント: python -m collectors.trends_collector"""
    parser = argparse.ArgumentParser(description="ITTO Trends Collector")
    parser.add_argument("--dry-run", action="store_true", help="DB書込みをスキップ")
    args = parser.parse_args()

    collector = TrendsCollector()
    if args.dry_run:
        keywords = collector.load_keywords()
        rows = collector.collect(keywords)
        logger.info("[dry-run] %d rows collected (not saved)", len(rows))
        for r in rows[:5]:
            print(r)
    else:
        result = collector.run()
        logger.info("Result: %s", result)


if __name__ == "__main__":
    main()
