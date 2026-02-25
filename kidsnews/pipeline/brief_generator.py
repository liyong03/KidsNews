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
                    "The brief rewritten as natural spoken prose — "
                    "no markdown symbols (#, **, -, ---). "
                    "Use sentence transitions instead of bullet points."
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
- Aim for ~1,200 words total (about 6 minutes to read)

Required structure for markdown_text:
## Good Morning, {name}! Today is {date}.
*(One exciting hook sentence about the biggest story)*

### Today's Top Story
*(~200 words on the most important approved article)*
[Read the full story →](URL_OF_ARTICLE_USED)

### In The News Today
*(3–4 sub-sections, ~120 words each, each with a ### sub-heading — use ### not ####)*
*(End EACH sub-section with a [Read more →](URL_OF_THAT_ARTICLE) link on its own line)*

### Cool Corner
*(The lightest / most fun article, ~100 words, upbeat tone)*
[Read more →](URL_OF_ARTICLE_USED)

### Word of the Day
**[Word]**: [simple definition]. Example from today's news: [sentence].

### Think About It
*(One open-ended question connecting today's news to the reader's life)*

IMPORTANT: Every story section (Top Story, each news sub-section, Cool Corner) MUST end
with a markdown link [Read the full story →](url) or [Read more →](url) pointing to the
exact URL of the source article used for that section. Use the URLs provided in the article list.

For the audio_script: rewrite the entire brief as flowing spoken sentences.
Remove all markdown formatting and links. Add spoken transitions ("Next up…", "And finally…").
"""


from dataclasses import dataclass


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
        system = SYSTEM_PROMPT.format(name=child.name, age=child.age, date=date)
        user_content = self._build_prompt(articles)

        response = self.llm.complete(
            system=system,
            messages=[{"role": "user", "content": user_content}],
            tools=[GENERATE_BRIEF_TOOL],
            max_tokens=4096,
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
