import logging

from kidsnews.database.models import RawArticle
from kidsnews.database.models import Child
from kidsnews.llm.base import LLMProvider

logger = logging.getLogger(__name__)

# ── Tool schema (Anthropic format — adapters convert as needed) ──────────────

GENERATE_BRIEF_TOOL: dict = {
    "name": "generate_brief",
    "description": (
        "Generate a structured daily news brief for a child reader aged 10–14."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "markdown_text": {
                "type": "string",
                "description": (
                    "Full brief in markdown, ~1200 words. "
                    "Must include sections: Top Story, In The News Today, "
                    "Cool Corner, Word of the Day, Think About It."
                ),
            },
            "audio_script": {
                "type": "string",
                "description": (
                    "A spoken podcast script covering every article — "
                    "no markdown symbols (#, **, -, ---, [links]). "
                    "Target {audio_words} words. "
                    "Expand each story with extra detail, vivid comparisons, and "
                    "questions that make listeners think. Use lively transitions "
                    "('Up next…', 'Here's a wild one…', 'And to finish…'). "
                    "Open with a warm greeting and close with an encouraging sign-off."
                ),
            },
            "word_of_day":    {"type": "string", "description": "A single vocabulary word from today's news."},
            "word_definition": {"type": "string", "description": "Plain-language definition suitable for a 12-year-old."},
            "think_about_it": {"type": "string", "description": "One open-ended discussion question for family dinner."},
        },
        "required": [
            "markdown_text", "audio_script",
            "word_of_day", "word_definition", "think_about_it",
        ],
    },
}

SYSTEM_PROMPT = """\
You are a friendly news anchor writing a daily brief for {name}, aged {age}.

Guidelines:
- Target Flesch-Kincaid Grade 6–8 (clear, engaging, not condescending)
- Use analogies to school, sports, games, or everyday life
- Be enthusiastic — this should feel like a highlight reel, not homework
- Aim for ~{target_words} words total

Required structure for markdown_text:
## Good Morning, {name}! Today is {date}.
*(One exciting hook sentence about the biggest story)*

### Today's Top Story
*(~200 words on the most interesting approved article)*
[Read the full story →](URL_OF_ARTICLE_USED)

### In The News Today
*({news_count} sub-sections — one for EVERY remaining article except the last one — ~120 words each)*
*(Give each sub-section its own bold title on the same line, like: **Title** — story here)*
*(End EACH sub-section with a [Read more →](URL_OF_THAT_ARTICLE) link on its own line)*

### Cool Corner
*(Use the last remaining article, ~100 words, upbeat tone)*
[Read more →](URL_OF_ARTICLE_USED)

### Word of the Day
**[Word]**: [simple definition]. Example from today's news: [sentence].

### Think About It
*(One open-ended question connecting today's news to the reader's life)*

CRITICAL: You are given {total} articles. You MUST use ALL {total} of them — one per section.
- Today's Top Story = 1 article
- In The News Today = {news_count} articles (one sub-section each)
- Cool Corner = 1 article
Do NOT skip or combine any article. Every article gets its own section with a link.

Every story section MUST end with a markdown link pointing to the exact URL of that article.

For the audio_script:
- Target exactly {audio_words} words (this is non-negotiable — count carefully)
- Cover every article; spend ~{audio_words_per_article} words on each story
- DO NOT just copy the markdown — expand each story with richer detail, vivid analogies,
  and rhetorical questions ("Can you imagine…?", "Here's the cool part…")
- Open with "Good morning, {name}! Welcome to your KidsNews daily brief."
- Close with an encouraging sign-off ("That's all for today — stay curious!")
- No markdown symbols, no URLs, no bullet points
"""


import copy
from dataclasses import dataclass


def _tool_with_audio_words(audio_words: int) -> dict:
    """Return a copy of GENERATE_BRIEF_TOOL with the audio_words target filled in."""
    tool = copy.deepcopy(GENERATE_BRIEF_TOOL)
    desc = tool["input_schema"]["properties"]["audio_script"]["description"]
    tool["input_schema"]["properties"]["audio_script"]["description"] = desc.format(
        audio_words=audio_words
    )
    return tool


@dataclass
class BriefOutput:
    markdown_text: str
    audio_script: str
    word_of_day: str
    word_definition: str
    think_about_it: str
    estimated_read_minutes: float


class BriefGenerator:
    """Generates a child-friendly daily brief from approved articles via LLM."""

    def __init__(self, llm_provider: LLMProvider):
        self.llm = llm_provider

    def generate(
        self,
        articles: list[RawArticle],
        child: Child,
        date: str,
    ) -> BriefOutput:
        total = len(articles)
        # Top Story (1) + Cool Corner (1) = 2 fixed; rest go into "In The News"
        news_count = max(total - 2, 1)
        target_words = 400 + total * 130          # markdown brief scales with articles
        # Audio: 150-word intro/outro + ~130 words per article ≈ 5-6 min at 130 wpm
        audio_words = 150 + total * 130
        audio_words_per_article = audio_words // total
        system = SYSTEM_PROMPT.format(
            name=child.name,
            age=child.age,
            date=date,
            total=total,
            news_count=news_count,
            target_words=target_words,
            audio_words=audio_words,
            audio_words_per_article=audio_words_per_article,
        )
        user_content = self._build_prompt(articles)

        # Stamp dynamic counts into the tool description so the LLM sees them
        tool = _tool_with_audio_words(audio_words)

        response = self.llm.complete(
            system=system,
            messages=[{"role": "user", "content": user_content}],
            tools=[tool],
            max_tokens=6000,
        )

        return self._parse_response(response)

    # ------------------------------------------------------------------

    @staticmethod
    def _build_prompt(articles: list[RawArticle]) -> str:
        lines = [f"Please write today's brief using these {len(articles)} approved articles:\n"]
        for i, a in enumerate(articles, 1):
            lines.append(
                f"{i}. [{a.topic_slug.upper()}] {a.title}\n"
                f"   Source: {a.source_name}\n"
                f"   URL: {a.url}\n"
                f"   Snippet: {a.content_snippet or '(no snippet)'}\n"
            )
        return "\n".join(lines)

    @staticmethod
    def _parse_response(response) -> BriefOutput:
        if not response.tool_calls:
            raise RuntimeError("LLM returned no tool calls for brief generation.")

        data: dict = response.tool_calls[0].get("input", {})

        markdown_text = data.get("markdown_text", "")
        word_count = len(markdown_text.split())
        estimated_minutes = round(word_count / 200, 1)

        return BriefOutput(
            markdown_text=markdown_text,
            audio_script=data.get("audio_script", ""),
            word_of_day=data.get("word_of_day", ""),
            word_definition=data.get("word_definition", ""),
            think_about_it=data.get("think_about_it", ""),
            estimated_read_minutes=estimated_minutes,
        )
