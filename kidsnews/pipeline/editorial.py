import logging

from kidsnews.config import settings
from kidsnews.database.models import EditorialRating, RawArticle
from kidsnews.llm.base import LLMProvider

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Tool schema (Anthropic format — adapters convert as needed)
# ------------------------------------------------------------------

RATE_ARTICLES_TOOL: dict = {
    "name": "rate_articles",
    "description": (
        "Rate each article for child safety and age-appropriateness "
        "for kids aged 10–14."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ratings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "article_id":          {"type": "integer"},
                        "is_safe":             {"type": "boolean"},
                        "age_score":           {"type": "integer", "minimum": 1, "maximum": 5},
                        "simplified_headline": {"type": "string"},
                        "flag_reason":         {"type": "string"},
                    },
                    "required": ["article_id", "is_safe", "age_score", "simplified_headline"],
                },
            }
        },
        "required": ["ratings"],
    },
}

SYSTEM_PROMPT = """\
You are a child safety editor for a news app aimed at kids aged 6–14.

For each article, rate:

1. is_safe (true/false)
   Mark FALSE only if the article contains:
   - Graphic or gory descriptions of injury, death, or violence
   - Sexual content or adult relationships
   - Detailed descriptions of drugs, crime methods, or self-harm
   - Deeply traumatic content with no educational value for children

   Mark TRUE for age-appropriate coverage of:
   - Wars, conflicts, and geopolitical events reported factually (e.g. "fighting continues",
     "ceasefire agreed") WITHOUT graphic casualty details or disturbing imagery descriptions
   - Natural disasters reported factually
   - Political events, elections, and protests described at a high level
   - Any topic from science, sports, nature, health, arts, history, technology

2. age_score (1–5) — how engaging and appropriate for a curious kid of the given age?
   5 = Perfect: exciting, educational, clearly explained (space, animals, science, world events)
   4 = Good: interesting and accessible with a little context
   3 = Acceptable: relevant but dry, or needs some background knowledge
   2 = Poor: heavy jargon, purely technical, or requires adult-level context
   1 = Not suitable: incomprehensible or entirely adult-focused

3. simplified_headline — rewrite the headline in plain, friendly language a child would understand.
   For world events, explain the "why it matters" briefly in the headline.

4. flag_reason — brief explanation if is_safe is false (otherwise omit).

KEEP: world events reported factually, conflicts with diplomatic context, elections, protests,
      natural disasters, sports, science discoveries, animal stories, health tips, inventions.
FLAG: graphic violence descriptions, explicit gore, sexual content, detailed crime methods,
      self-harm instructions, deeply traumatic content with no educational purpose.\
"""


class EditorialEngine:
    """Batch-rates articles via LLM tool-use and returns approved ones."""

    def __init__(self, llm_provider: LLMProvider):
        self.llm = llm_provider

    def rate_and_select(
        self,
        articles: list[RawArticle],
        child_age: int,
        max_articles: int | None = None,
    ) -> tuple[list[RawArticle], list[EditorialRating]]:
        """Rate all articles, return (approved_articles, all_ratings).

        approved_articles are safe, meet the min age score, sorted by
        age_score descending, and capped at max_articles.
        all_ratings includes every article (safe and filtered) for logging.
        """
        if not articles:
            return [], []

        if max_articles is None:
            max_articles = settings.max_articles_in_brief

        user_message = self._build_prompt(articles, child_age)
        response = self.llm.complete(
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
            tools=[RATE_ARTICLES_TOOL],
        )

        ratings = self._parse_ratings(response, articles)
        approved = self._filter_and_rank(articles, ratings, max_articles)
        return approved, ratings

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_prompt(articles: list[RawArticle], child_age: int) -> str:
        lines = [
            f"Please rate the following {len(articles)} articles "
            f"for a {child_age}-year-old reader:\n"
        ]
        for a in articles:
            snippet = a.content_snippet or "(no snippet available)"
            lines.append(f"Article {a.id}:\nHeadline: {a.title}\nSnippet: {snippet}\n")
        return "\n".join(lines)

    @staticmethod
    def _parse_ratings(response, articles: list[RawArticle]) -> list[EditorialRating]:
        if not response.tool_calls:
            logger.warning("LLM returned no tool calls — returning empty ratings.")
            return []

        raw_ratings: list[dict] = (
            response.tool_calls[0].get("input", {}).get("ratings") or []
        )
        article_id_set = {a.id for a in articles}
        ratings: list[EditorialRating] = []

        for r in raw_ratings:
            article_id = r.get("article_id")
            if article_id not in article_id_set:
                logger.warning("LLM returned rating for unknown article_id %s", article_id)
                continue

            ratings.append(EditorialRating(
                raw_article_id=article_id,
                is_safe=bool(r.get("is_safe", False)),
                age_score=max(1, min(5, int(r.get("age_score", 1)))),
                simplified_headline=r.get("simplified_headline", ""),
                flag_reason=r.get("flag_reason") or None,
            ))

        return ratings

    @staticmethod
    def _filter_and_rank(
        articles: list[RawArticle],
        ratings: list[EditorialRating],
        max_articles: int,
    ) -> list[RawArticle]:
        from collections import defaultdict

        article_map = {a.id: a for a in articles}

        # Build approved pool sorted by age_score descending
        approved: list[tuple[int, RawArticle]] = []
        for rating in ratings:
            if not rating.is_safe:
                continue
            if rating.age_score < settings.min_age_score:
                continue
            article = article_map.get(rating.raw_article_id)
            if article:
                approved.append((rating.age_score, article))

        if not approved:
            return []

        approved.sort(key=lambda x: x[0], reverse=True)

        # Group by topic, score-ordered within each group
        topic_pools: dict[str, list[tuple[int, RawArticle]]] = defaultdict(list)
        for score, article in approved:
            topic_pools[article.topic_slug].append((score, article))

        # Phase 1: guarantee exactly one best article per topic — no cap.
        # Topics ordered by their best score so the strongest topics lead the brief.
        topics_by_best = sorted(
            topic_pools.keys(), key=lambda t: topic_pools[t][0][0], reverse=True
        )
        selected: list[RawArticle] = []
        selected_ids: set[int] = set()

        for topic in topics_by_best:
            best_article = topic_pools[topic][0][1]
            selected.append(best_article)
            selected_ids.add(best_article.id)

        # Phase 2: fill any remaining slots (up to max_articles) with the
        # best unselected articles, in case max_articles > num_topics.
        for _, article in approved:
            if len(selected) >= max_articles:
                break
            if article.id not in selected_ids:
                selected.append(article)
                selected_ids.add(article.id)

        return selected
