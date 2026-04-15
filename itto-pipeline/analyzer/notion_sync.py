"""
ITTO Pipeline — Notion 초안 동기화.
content_drafts → Notion Database 페이지 생성.
"""
import logging
from datetime import datetime, timezone

from notion_client import Client as NotionClient

from config import settings
from db.client import get_client

logger = logging.getLogger(__name__)


class NotionSync:
    def __init__(self) -> None:
        self.notion = NotionClient(auth=settings.NOTION_TOKEN)
        self.db_id = settings.NOTION_DATABASE_ID

    def _to_props(self, draft: dict) -> dict:
        """content_drafts 행 → Notion page properties."""
        return {
            "Name": {"title": [{"text": {"content": draft.get("headline", "")[:100]}}]},
            "Platform": {"select": {"name": draft.get("platform", "x")}},
            "Status": {"select": {"name": draft.get("status", "pending")}},
            "Hashtags": {
                "multi_select": [
                    {"name": tag.lstrip("#")[:100]}
                    for tag in (draft.get("hashtags") or [])[:5]
                ]
            },
            "CTA": {"rich_text": [{"text": {"content": (draft.get("cta") or "")[:100]}}]},
            "CreatedAt": {"date": {"start": datetime.now(timezone.utc).isoformat()}},
        }

    def _to_blocks(self, draft: dict) -> list[dict]:
        """draft body → Notion paragraph blocks."""
        body = draft.get("body", "")
        return [
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{"type": "text", "text": {"content": body[:2000]}}]
                },
            }
        ]

    def push_drafts(self, draft_ids: list[str] | None = None) -> int:
        """
        content_drafts をNotion に同期.
        draft_ids が None の場合は status='pending' の全件を対象.
        Returns: 同期成功件数.
        """
        if draft_ids is not None:
            q = get_client().table("content_drafts").select("*").in_("draft_id", draft_ids)
        else:
            q = get_client().table("content_drafts").select("*").eq("status", "pending")

        resp = q.execute()
        drafts = resp.data
        synced = 0

        for draft in drafts:
            try:
                page = self.notion.pages.create(
                    parent={"database_id": self.db_id},
                    properties=self._to_props(draft),
                    children=self._to_blocks(draft),
                )
                # notion_page_id を更新
                get_client().table("content_drafts").update(
                    {"notion_page_id": page["id"], "status": "synced"}
                ).eq("draft_id", draft["draft_id"]).execute()
                synced += 1
                logger.info("[notion_sync] synced draft_id=%s page_id=%s", draft["draft_id"], page["id"])
            except Exception as e:
                logger.warning("[notion_sync] failed draft_id=%s: %s", draft.get("draft_id"), e)

        logger.info("[notion_sync] %d/%d drafts synced", synced, len(drafts))
        return synced


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="ITTO Notion Sync")
    parser.add_argument("--draft-ids", nargs="*", help="同期対象 draft_id リスト")
    args = parser.parse_args()

    sync = NotionSync()
    count = sync.push_drafts(draft_ids=args.draft_ids)
    logger.info("Notion sync complete: %d synced", count)


if __name__ == "__main__":
    main()
