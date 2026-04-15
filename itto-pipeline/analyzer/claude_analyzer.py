"""
ITTO Pipeline — OpenAI API 트렌드 분석 + 콘텐츠 초안 생성.
MODEL: gpt-5-mini (Phase 5).
- collection_logs gate: 직전 24h 수집 성공 여부 확인.
- JSON 강제 출력: 파싱 실패 시 1회 재시도.
- tenacity 429 재시도: 지수 백오프 3회.
"""
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import openai
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config import settings
from db.client import get_client

logger = logging.getLogger(__name__)

ANALYSIS_PROMPT_SYSTEM = """\
You are a SNS content strategist targeting Japanese women (20s-30s) interested in Korean lifestyle (food, beauty, fashion, K-drama, K-pop).
Your role: analyze collected social data, identify trending topics, and generate engaging SNS draft posts in Japanese.

Output ONLY valid JSON matching this exact schema:
{
  "trending_topics": [
    {
      "topic": "string (日本語)",
      "reason": "string (why trending, max 100 chars)",
      "engagement_score": 0-100,
      "keywords": ["string"]
    }
  ],
  "insights": {
    "top_emotion": "string",
    "peak_hours": "string",
    "content_style": "string"
  },
  "drafts": [
    {
      "platform": "x" or "instagram",
      "headline": "string (日本語, max 50 chars)",
      "body": "string (日本語, X: max 140 chars, IG: max 300 chars)",
      "hashtags": ["string"],
      "cta": "string (call to action, max 30 chars)",
      "topic_index": 0
    }
  ]
}
"""


class ClaudeAnalyzer:
    MODEL = "gpt-5-mini"
    REQUIRED_COLLECTORS = {"rss", "trends", "yahoo"}

    def __init__(self) -> None:
        self.client = openai.OpenAI(api_key=settings.OPENAI_API_KEY)

    # ── 수집 gate ────────────────────────────────────────────────

    def _check_collection_gate(self) -> None:
        """
        직전 24h 수집 성공 여부 확인.
        필수 수집기 중 1개라도 미성공 시 RuntimeError → 분석 중단.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        resp = (
            get_client()
            .table("collection_logs")
            .select("collector")
            .eq("status", "success")
            .gte("started_at", cutoff)
            .execute()
        )
        succeeded = {r["collector"] for r in resp.data}
        missing = self.REQUIRED_COLLECTORS - succeeded
        if missing:
            from alerts.slack import SlackAlerter
            SlackAlerter().send(
                "WARN",
                "분석 스킵 — gate fail",
                f"직전 24h 성공 수집 없는 collector: {missing}",
            )
            raise RuntimeError(f"Collection gate fail: {missing}")

    # ── 데이터 수집 ──────────────────────────────────────────────

    def _fetch_window(self, hours: int = 24) -> dict:
        """최근 N시간 데이터 요약."""
        since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        c = get_client()
        return {
            "x": c.table("x_posts")
            .select("content,likes,retweets,keyword")
            .gte("posted_at", since)
            .order("likes", desc=True)
            .limit(100)
            .execute()
            .data,
            "trends": c.table("trends")
            .select("keyword,score,related")
            .gte("collected_at", since)
            .order("score", desc=True)
            .limit(30)
            .execute()
            .data,
            "yahoo": c.table("yahoo_qa")
            .select("question,keyword")
            .gte("posted_at", since)
            .limit(30)
            .execute()
            .data,
            "news": c.table("news_articles")
            .select("title,keyword")
            .gte("published_at", since)
            .limit(30)
            .execute()
            .data,
        }

    def _build_prompt(self, window: dict) -> str:
        """데이터 윈도우 → 분석 prompt."""
        def summarize(items: list, key: str, limit: int = 20) -> str:
            return "\n".join(
                f"- {str(item.get(key, ''))[:200]}" for item in items[:limit]
            )

        return f"""Analyze the following collected social data from the last 24 hours and generate content strategy.

## X (Twitter) Top Posts (by likes):
{summarize(window['x'], 'content')}

## Google Trends (JP):
{summarize(window['trends'], 'keyword')}

## Yahoo Chiebukuro Questions:
{summarize(window['yahoo'], 'question')}

## News Articles:
{summarize(window['news'], 'title')}

Generate exactly 5 trending topics and 10 draft posts (2 per topic: 1 for X, 1 for Instagram).
All text must be in Japanese. Follow the JSON schema exactly."""

    # ── Claude API 호출 ──────────────────────────────────────────

    @retry(
        retry=retry_if_exception_type(openai.RateLimitError),
        wait=wait_exponential(multiplier=1, min=4, max=60),
        stop=stop_after_attempt(3),
    )
    def _call_claude(self, prompt: str) -> str:
        msg = self.client.chat.completions.create(
            model=self.MODEL,
            max_tokens=4096,
            messages=[
                {"role": "system", "content": ANALYSIS_PROMPT_SYSTEM},
                {"role": "user", "content": prompt},
            ],
        )
        return msg.choices[0].message.content

    def _parse_json(self, raw: str) -> dict:
        """JSON 파싱. 실패 시 1회 재시도 (마크다운 코드블록 제거)."""
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # ```json ... ``` 블록 제거 후 재시도
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("```", 2)[-1] if "```" in cleaned[3:] else cleaned
                cleaned = cleaned.lstrip("json").strip().rstrip("```").strip()
            return json.loads(cleaned)

    # ── DB 저장 ──────────────────────────────────────────────────

    def _save_analysis(self, run_id: str, result: dict) -> None:
        get_client().table("analysis_results").insert(
            {
                "run_id": run_id,
                "source_table": "multi",
                "insights": result.get("insights", {}),
                "trending_topics": result.get("trending_topics", []),
                "sentiment": {},
            }
        ).execute()

    def _generate_drafts(self, run_id: str, drafts: list[dict]) -> None:
        for draft in drafts:
            get_client().table("content_drafts").insert(
                {
                    "platform": draft.get("platform", "x"),
                    "headline": draft.get("headline", ""),
                    "body": draft.get("body", ""),
                    "hashtags": draft.get("hashtags", []),
                    "cta": draft.get("cta", ""),
                    "source_analysis_id": run_id,
                    "status": "pending",
                }
            ).execute()

    # ── 공개 진입점 ──────────────────────────────────────────────

    def analyze(self) -> str:
        """
        분석 실행 → run_id 반환.
        1. collection gate 확인
        2. 데이터 수집
        3. Claude API 호출
        4. DB 저장 (analysis_results + content_drafts)
        """
        self._check_collection_gate()

        run_id = str(uuid.uuid4())
        logger.info("[analyzer] Starting analysis run_id=%s", run_id)

        window = self._fetch_window()
        prompt = self._build_prompt(window)

        raw = self._call_claude(prompt)
        result = self._parse_json(raw)

        self._save_analysis(run_id, result)
        drafts = result.get("drafts", [])
        self._generate_drafts(run_id, drafts)

        logger.info(
            "[analyzer] Done: %d topics, %d drafts saved",
            len(result.get("trending_topics", [])),
            len(drafts),
        )
        return run_id


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="ITTO Claude Analyzer")
    parser.add_argument("--dry-run", action="store_true", help="Claude 호출만, DB 저장 안함")
    args = parser.parse_args()

    analyzer = ClaudeAnalyzer()
    if args.dry_run:
        window = analyzer._fetch_window()
        prompt = analyzer._build_prompt(window)
        logger.info("[dry-run] prompt length=%d chars", len(prompt))
        print(prompt[:500])
    else:
        run_id = analyzer.analyze()
        logger.info("Analysis complete: run_id=%s", run_id)


if __name__ == "__main__":
    main()
