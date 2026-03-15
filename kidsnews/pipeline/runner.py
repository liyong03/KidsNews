import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from kidsnews.config import settings
from kidsnews.database.db import get_child_with_topics, get_db
from kidsnews.database.models import Child, Delivery, EditorialRating, RawArticle
from kidsnews.llm import get_llm_provider
from kidsnews.pipeline.brief_generator import BriefGenerator, BriefOutput
from kidsnews.pipeline.editorial import EditorialEngine
from kidsnews.pipeline.email_sender import EmailSender
from kidsnews.pipeline.news_fetcher import NewsFetcher
from kidsnews.pipeline.podcast_generator import PodcastGenerator

logger = logging.getLogger(__name__)

MIN_APPROVED_ARTICLES = 3


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class PipelineRunner:
    """Orchestrates the full pipeline for one child per day."""

    def __init__(self, db_path: str | None = None, dry_run: bool = False,
                 force: bool = False):
        self.db_path = db_path or settings.database_path
        self.dry_run = dry_run
        self.force = force

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run_for_child(self, child_id: int, date: str,
                      prefetched_articles: list[RawArticle] | None = None) -> Delivery:
        """Run the full pipeline for one child. Returns the Delivery record.

        If *prefetched_articles* is provided, filters them by the child's
        topics instead of calling NewsAPI again.
        """
        child = get_child_with_topics(child_id, self.db_path)
        if not child:
            raise ValueError(f"Child with id={child_id} not found.")

        delivery = self._get_or_create_delivery(child_id, date)
        if delivery.status in ("sent", "skipped"):
            if self.force:
                logger.info("Force-replacing %s delivery for child=%s date=%s.",
                            delivery.status, child_id, date)
                self._delete_delivery(delivery.id)
                delivery = self._get_or_create_delivery(child_id, date)
            else:
                logger.info("Delivery already %s for child=%s date=%s — skipping.",
                            delivery.status, child_id, date)
                return delivery

        self._update_delivery(delivery.id, status="generating", started_at=_now())

        try:
            # 1 — Fetch news (use prefetched if available)
            if prefetched_articles is not None:
                child_topic_set = set(child.topics)
                articles = [a for a in prefetched_articles
                            if a.topic_slug in child_topic_set]
            else:
                articles = NewsFetcher(db_path=self.db_path).fetch(child.topics, date)

            # 2 — Rate and select
            llm = get_llm_provider()
            approved, ratings = EditorialEngine(llm).rate_and_select(articles, child.age)

            if len(approved) < MIN_APPROVED_ARTICLES:
                logger.warning("Only %d approved articles for child=%s — skipping.",
                               len(approved), child_id)
                return self._update_delivery(delivery.id, status="skipped",
                                             completed_at=_now())

            # Save editorial ratings and delivery-article links
            self._save_ratings(ratings)
            self._save_delivery_articles(delivery.id, approved)

            # 3 — Generate brief
            brief = BriefGenerator(llm).generate(approved, child, date)
            self._update_delivery(delivery.id, brief_text=brief.markdown_text)

            # 4 — Generate podcast
            audio_path: str | None = None
            try:
                audio_path = PodcastGenerator().generate(brief.audio_script, child_id, date)
            except Exception as exc:
                logger.warning("Podcast generation failed: %s", exc)

            # 5 — Send email (skip in dry-run mode)
            message_id: str | None = None
            if not self.dry_run:
                message_id = EmailSender().send(child, brief, audio_path, date, articles=approved)

            return self._update_delivery(
                delivery.id,
                status="sent" if not self.dry_run else "generating",
                audio_file_path=audio_path,
                email_message_id=message_id,
                error_message=None,
                completed_at=_now(),
            )

        except Exception as exc:
            logger.error("Pipeline failed for child=%s: %s", child_id, exc, exc_info=True)
            return self._update_delivery(
                delivery.id,
                status="failed",
                error_message=str(exc),
                completed_at=_now(),
            )

    def run_all_active_children(self, date: str, max_workers: int | None = None) -> list[Delivery]:
        """Run the pipeline for every active child using a thread pool.

        News is pre-fetched once for all unique topics across children,
        then filtered per-child to avoid redundant API calls.
        """
        with get_db(self.db_path) as conn:
            child_ids = [r["id"] for r in conn.execute(
                "SELECT id FROM children WHERE is_active = 1"
            ).fetchall()]

        # Pre-fetch: gather all unique topics across all children
        all_topics: set[str] = set()
        for cid in child_ids:
            child = get_child_with_topics(cid, self.db_path)
            if child:
                all_topics.update(child.topics)

        prefetched: list[RawArticle] = []
        if all_topics:
            logger.info("Pre-fetching news for %d unique topics", len(all_topics))
            prefetched = NewsFetcher(db_path=self.db_path).fetch(
                list(all_topics), date
            )

        workers = max_workers or settings.pipeline_max_workers
        logger.info(
            "Running pipeline for %d children with max_workers=%d",
            len(child_ids), workers,
        )

        deliveries: list[Delivery] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(self.run_for_child, cid, date, prefetched): cid
                for cid in child_ids
            }
            for future in as_completed(futures):
                cid = futures[future]
                try:
                    d = future.result()
                    deliveries.append(d)
                    logger.info("child=%s status=%s", cid, d.status)
                except Exception as exc:
                    logger.error("Unhandled error for child=%s: %s", cid, exc)

        return deliveries

    # ------------------------------------------------------------------
    # DB helpers
    # ------------------------------------------------------------------

    def _get_or_create_delivery(self, child_id: int, date: str) -> Delivery:
        with get_db(self.db_path) as conn:
            row = conn.execute(
                "SELECT id, child_id, delivery_date, status, brief_text, "
                "audio_file_path, email_message_id, error_message, started_at, completed_at "
                "FROM deliveries WHERE child_id = ? AND delivery_date = ?",
                (child_id, date),
            ).fetchone()

            if row:
                return Delivery(
                    id=row["id"], child_id=row["child_id"],
                    delivery_date=row["delivery_date"], status=row["status"],
                    brief_text=row["brief_text"],
                    audio_file_path=row["audio_file_path"],
                    email_message_id=row["email_message_id"],
                    error_message=row["error_message"],
                    started_at=row["started_at"], completed_at=row["completed_at"],
                )

            cursor = conn.execute(
                "INSERT INTO deliveries (child_id, delivery_date, status) VALUES (?, ?, 'pending')",
                (child_id, date),
            )
            return Delivery(id=cursor.lastrowid, child_id=child_id,
                            delivery_date=date, status="pending")

    def _update_delivery(self, delivery_id: int, **fields) -> Delivery:
        if not fields:
            return self._load_delivery(delivery_id)

        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [delivery_id]
        with get_db(self.db_path) as conn:
            conn.execute(
                f"UPDATE deliveries SET {set_clause} WHERE id = ?", values
            )
        return self._load_delivery(delivery_id)

    def _load_delivery(self, delivery_id: int) -> Delivery:
        with get_db(self.db_path) as conn:
            row = conn.execute(
                "SELECT id, child_id, delivery_date, status, brief_text, "
                "audio_file_path, email_message_id, error_message, started_at, completed_at "
                "FROM deliveries WHERE id = ?",
                (delivery_id,),
            ).fetchone()
        return Delivery(
            id=row["id"], child_id=row["child_id"],
            delivery_date=row["delivery_date"], status=row["status"],
            brief_text=row["brief_text"], audio_file_path=row["audio_file_path"],
            email_message_id=row["email_message_id"], error_message=row["error_message"],
            started_at=row["started_at"], completed_at=row["completed_at"],
        )

    def _delete_delivery(self, delivery_id: int) -> None:
        with get_db(self.db_path) as conn:
            conn.execute("DELETE FROM delivery_articles WHERE delivery_id = ?", (delivery_id,))
            conn.execute("DELETE FROM deliveries WHERE id = ?", (delivery_id,))

    def _save_ratings(self, ratings: list[EditorialRating]) -> None:
        with get_db(self.db_path) as conn:
            conn.executemany(
                """INSERT OR IGNORE INTO editorial_ratings
                   (raw_article_id, is_safe, age_score, simplified_headline, flag_reason)
                   VALUES (?, ?, ?, ?, ?)""",
                [
                    (r.raw_article_id, int(r.is_safe), r.age_score,
                     r.simplified_headline, r.flag_reason)
                    for r in ratings
                ],
            )

    def _save_delivery_articles(self, delivery_id: int, articles: list[RawArticle]) -> None:
        with get_db(self.db_path) as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO delivery_articles (delivery_id, raw_article_id, display_order) "
                "VALUES (?, ?, ?)",
                [(delivery_id, a.id, i) for i, a in enumerate(articles)],
            )
