import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from newsapi import NewsApiClient

from kidsnews.config import settings
from kidsnews.database.db import get_db
from kidsnews.database.models import RawArticle

logger = logging.getLogger(__name__)


class NewsFetcher:
    """Fetches articles from NewsAPI and caches them in the raw_articles table.

    For each topic we call two endpoints:
      - get_everything  — broad keyword search, sorted by publishedAt (recency-first
                          for current-events topics) or relevancy (evergreen topics)
      - get_top_headlines — today's breaking news matching the topic keywords;
                            used for topics where freshness matters most
    Results are merged and deduplicated before being persisted.
    """

    TOPIC_QUERIES: dict[str, str] = {
        "space":       (
            "NASA OR SpaceX OR space exploration OR rocket launch OR satellite OR "
            "planet OR asteroid OR comet OR astronomy OR telescope OR astronaut OR ISS"
        ),
        "animals":     (
            "animal OR wildlife OR endangered species OR animal behavior OR creature OR "
            "bird OR mammal OR reptile OR insect OR zoo OR conservation OR extinction OR "
            "migration OR habitat"
        ),
        "science":     (
            "science OR research OR discovery OR experiment OR scientist OR biology OR "
            "chemistry OR physics OR genetics OR DNA OR vaccine OR climate research OR "
            "fossil OR evolution OR quantum"
        ),
        "technology":  (
            "artificial intelligence OR AI OR robot OR technology OR gadget OR app OR "
            "software OR cybersecurity OR electric vehicle OR drone OR smartphone OR "
            "virtual reality OR augmented reality OR chip OR semiconductor"
        ),
        "environment": (
            "climate change OR global warming OR renewable energy OR solar OR wind power OR "
            "pollution OR plastic OR deforestation OR wildfire OR flood OR drought OR "
            "conservation OR carbon OR greenhouse OR biodiversity"
        ),
        "history":     (
            "history OR ancient OR archaeology OR museum OR artifact OR fossil OR "
            "civilization OR excavation OR ruins OR heritage OR historical OR discovery OR "
            "dynasty OR empire OR medieval"
        ),
        "sports":      (
            "sports OR championship OR Olympics OR tournament OR athlete OR record OR "
            "soccer OR football OR basketball OR tennis OR cricket OR swimming OR "
            "gold medal OR World Cup OR league"
        ),
        "arts":        (
            "art OR music OR film OR movie OR book OR creativity OR award OR performance OR "
            "theater OR concert OR exhibition OR artist OR musician OR author OR "
            "animation OR festival"
        ),
        "world":       (
            "war OR conflict OR ceasefire OR peace talks OR diplomacy OR election OR "
            "protest OR treaty OR sanctions OR humanitarian OR refugee OR crisis OR "
            "international OR government OR president OR United Nations OR NATO OR "
            "Iran OR Ukraine OR Gaza OR Middle East OR Africa OR Asia OR Europe"
        ),
        "health":      (
            "health OR medicine OR disease OR vaccine OR nutrition OR fitness OR "
            "mental health OR wellness OR hospital OR research OR pandemic OR virus OR "
            "treatment OR cancer OR heart disease OR children health"
        ),
        "inventions":  (
            "invention OR innovation OR engineering OR breakthrough OR patent OR "
            "prototype OR startup OR design OR solution OR 3D printing OR materials OR "
            "biotech OR nanotech OR renewable OR new technology"
        ),
        "oceans":      (
            "ocean OR marine OR coral reef OR sea creature OR underwater OR deep sea OR "
            "shark OR whale OR dolphin OR jellyfish OR submarine OR tsunami OR "
            "ocean pollution OR plastic waste OR sea level"
        ),
    }

    # Topics that benefit most from top-headlines (breaking/current events)
    TOP_HEADLINES_TOPICS: set[str] = {"world", "sports", "health", "environment", "science"}

    # Per-topic sort order: publishedAt for current events, relevancy for evergreen
    TOPIC_SORT: dict[str, str] = {
        "world":       "publishedAt",
        "sports":      "publishedAt",
        "health":      "publishedAt",
        "environment": "publishedAt",
        "science":     "publishedAt",
        "technology":  "publishedAt",
        "space":       "relevancy",
        "animals":     "relevancy",
        "history":     "relevancy",
        "arts":        "relevancy",
        "inventions":  "relevancy",
        "oceans":      "relevancy",
    }

    def __init__(self, db_path: str | None = None, client: NewsApiClient | None = None):
        self.db_path = db_path or settings.database_path
        self.client = client or NewsApiClient(api_key=settings.newsapi_key)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def fetch(self, topics: list[str], date: str) -> list[RawArticle]:
        """Fetch and cache articles for *topics* published on or after *date*.

        Calls both get_everything (broad search) and get_top_headlines (breaking
        news) for applicable topics, in parallel across topics.
        Results are deduplicated by URL.
        Returns the list of RawArticle objects (including already-cached ones).
        """
        with ThreadPoolExecutor(max_workers=min(len(topics), 5)) as pool:
            topic_results = list(pool.map(
                lambda t: self._fetch_topic(t, date), topics
            ))

        raw_items: list[tuple[dict, str]] = []
        seen_urls: set[str] = set()
        for items in topic_results:
            for item, topic in items:
                url = item.get("url", "")
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    raw_items.append((item, topic))

        logger.info("Fetched %d unique articles across %d topics", len(raw_items), len(topics))
        return self._save_and_return(raw_items)

    def _fetch_topic(self, topic: str, date: str) -> list[tuple[dict, str]]:
        """Fetch all articles for a single topic (everything + top_headlines)."""
        results: list[tuple[dict, str]] = []
        for item in self._fetch_everything(topic, date):
            results.append((item, topic))
        if topic in self.TOP_HEADLINES_TOPICS:
            for item in self._fetch_top_headlines(topic):
                results.append((item, topic))
        return results

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fetch_everything(self, slug: str, date: str) -> list[dict]:
        """Call get_everything for a single topic slug."""
        query = self.TOPIC_QUERIES.get(slug, slug)
        sort_by = self.TOPIC_SORT.get(slug, "publishedAt")
        from_date = (datetime.fromisoformat(date) - timedelta(days=2)).strftime("%Y-%m-%d")
        try:
            response = self.client.get_everything(
                q=query,
                language="en",
                sort_by=sort_by,
                page_size=settings.articles_per_topic,
                from_param=from_date,
            )
            articles = response.get("articles") or []
            logger.debug("get_everything '%s': %d articles", slug, len(articles))
            return articles
        except Exception as exc:
            logger.warning("NewsAPI get_everything error for topic '%s': %s", slug, exc)
            return []

    def _fetch_top_headlines(self, slug: str) -> list[dict]:
        """Call get_top_headlines for a topic to capture today's breaking news."""
        query = self.TOPIC_QUERIES.get(slug, slug)
        # Top-headlines supports shorter queries; use the first 3 OR-clauses to avoid errors
        short_query = " OR ".join(query.split(" OR ")[:4]).strip()
        try:
            response = self.client.get_top_headlines(
                q=short_query,
                language="en",
                page_size=min(settings.articles_per_topic, 10),
            )
            articles = response.get("articles") or []
            logger.debug("get_top_headlines '%s': %d articles", slug, len(articles))
            return articles
        except Exception as exc:
            logger.warning("NewsAPI get_top_headlines error for topic '%s': %s", slug, exc)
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
                        # Use the intended fetch topic, not the cached DB slug.
                        # An article may have been cached under a different topic
                        # from a previous run; using 'slug' ensures per-topic
                        # selection works correctly for this child.
                        topic_slug=slug,
                        title=row["title"],
                        url=row["url"],
                        source_name=row["source_name"] or "",
                        published_at=row["published_at"] or "",
                        content_snippet=row["content_snippet"] or "",
                    ))

        return result
