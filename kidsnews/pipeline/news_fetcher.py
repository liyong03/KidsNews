import hashlib
import logging
from datetime import datetime, timedelta

from newsapi import NewsApiClient

from kidsnews.config import settings
from kidsnews.database.db import get_db
from kidsnews.database.models import RawArticle

logger = logging.getLogger(__name__)


class NewsFetcher:
    """Fetches articles from NewsAPI and caches them in the raw_articles table."""

    TOPIC_QUERIES: dict[str, str] = {
        "science":  "science OR discovery OR research OR experiment",
        "sports":   "sports OR tournament OR championship OR athlete",
        "world":    "world news OR international OR global",
        "nature":   "nature OR wildlife OR environment OR animals",
        "space":    "NASA OR space OR rocket OR planet OR astronomy",
        "arts":     "art OR music OR movie OR book OR culture",
        "history":  "history OR ancient OR discovery OR archaeology",
        "health":   "health OR medicine OR nutrition OR exercise",
    }

    def __init__(self, db_path: str | None = None, client: NewsApiClient | None = None):
        self.db_path = db_path or settings.database_path
        self.client = client or NewsApiClient(api_key=settings.newsapi_key)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def fetch(self, topics: list[str], date: str) -> list[RawArticle]:
        """Fetch and cache articles for *topics* published on or after *date* (YYYY-MM-DD).

        Articles are deduplicated by URL across topics before being saved.
        Returns the list of RawArticle objects (including already-cached ones).
        """
        raw_items: list[tuple[dict, str]] = []  # (api_item, topic_slug)
        seen_urls: set[str] = set()

        for topic in topics:
            for item in self._call_api(topic, date):
                url = item.get("url", "")
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    raw_items.append((item, topic))

        return self._save_and_return(raw_items)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _call_api(self, slug: str, date: str) -> list[dict]:
        """Call NewsAPI for a single topic slug. Returns raw article dicts."""
        query = self.TOPIC_QUERIES.get(slug, slug)
        # Fetch from the day before so early-morning runs always find articles
        from_date = (datetime.fromisoformat(date) - timedelta(days=1)).strftime("%Y-%m-%d")
        try:
            response = self.client.get_everything(
                q=query,
                language="en",
                sort_by="relevancy",
                page_size=settings.articles_per_topic,
                from_param=from_date,
            )
            return response.get("articles") or []
        except Exception as exc:
            logger.warning("NewsAPI error for topic '%s': %s", slug, exc)
            return []

    def _save_and_return(self, items: list[tuple[dict, str]]) -> list[RawArticle]:
        """INSERT OR IGNORE each article, then read back the saved rows."""
        if not items:
            return []

        result: list[RawArticle] = []

        with get_db(self.db_path) as conn:
            for item, slug in items:
                url = item.get("url", "")
                if not url:
                    continue

                news_api_id = hashlib.md5(url.encode()).hexdigest()
                snippet = (item.get("content") or item.get("description") or "")[:500]
                source_name = (item.get("source") or {}).get("name") or ""

                conn.execute(
                    """INSERT OR IGNORE INTO raw_articles
                       (news_api_id, topic_slug, title, source_name, url, published_at, content_snippet)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        news_api_id,
                        slug,
                        item.get("title") or "",
                        source_name,
                        url,
                        item.get("publishedAt") or "",
                        snippet,
                    ),
                )

                row = conn.execute(
                    "SELECT id, news_api_id, topic_slug, title, source_name, "
                    "url, published_at, content_snippet FROM raw_articles "
                    "WHERE news_api_id = ?",
                    (news_api_id,),
                ).fetchone()

                if row:
                    result.append(RawArticle(
                        id=row["id"],
                        news_api_id=row["news_api_id"],
                        topic_slug=row["topic_slug"],
                        title=row["title"],
                        url=row["url"],
                        source_name=row["source_name"] or "",
                        published_at=row["published_at"] or "",
                        content_snippet=row["content_snippet"] or "",
                    ))

        return result
