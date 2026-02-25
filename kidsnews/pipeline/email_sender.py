import base64
import logging
import re
from pathlib import Path

import resend
from jinja2 import Environment, FileSystemLoader

from kidsnews.config import settings
from kidsnews.database.models import Child, RawArticle
from kidsnews.pipeline.brief_generator import BriefOutput

logger = logging.getLogger(__name__)

_TEMPLATE_DIR = Path(__file__).parent.parent / "templates"
_JINJA_ENV = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=False)


class EmailSender:
    """Renders the daily brief and sends it via Resend."""

    def send(
        self,
        child: Child,
        brief: BriefOutput,
        audio_path: str | None,
        date: str,
        articles: list[RawArticle] | None = None,
    ) -> str:
        """Send the brief email. Returns the Resend message ID."""
        resend.api_key = settings.resend_api_key

        date_display = _format_date(date)
        brief_html = _markdown_to_html(brief.markdown_text)

        # Resolve audio: URL passes straight through; local file becomes an attachment.
        audio_url: str | None = None
        has_podcast_attachment = False
        attachments: list[dict] = []

        if audio_path:
            if audio_path.startswith("http://") or audio_path.startswith("https://"):
                audio_url = audio_path
            else:
                audio_file = Path(audio_path)
                if audio_file.exists():
                    encoded = base64.b64encode(audio_file.read_bytes()).decode("utf-8")
                    attachments.append({
                        "filename": f"KidsNews_{date}.mp3",
                        "content": encoded,
                    })
                    has_podcast_attachment = True
                    logger.info("Attaching podcast: %s (%d KB)",
                                audio_file.name, audio_file.stat().st_size // 1024)

        # Build article list for template (simplified_headline + url + source_name)
        article_links = []
        if articles:
            for a in articles:
                article_links.append({
                    "headline": a.title,
                    "url": a.url,
                    "source": a.source_name,
                })

        common = dict(
            date=date,
            audio_url=audio_url,
            has_podcast_attachment=has_podcast_attachment,
            estimated_minutes=brief.estimated_read_minutes,
            article_links=article_links,
            word_of_day=brief.word_of_day,
            word_definition=brief.word_definition,
            think_about_it=brief.think_about_it,
            delivery_email=child.delivery_email,
        )

        html_body = _JINJA_ENV.get_template("email_brief.html").render(
            child_name=child.name,
            date_display=date_display,
            brief_html=brief_html,
            **common,
        )

        text_body = _JINJA_ENV.get_template("email_brief_text.txt").render(
            child_name=child.name,
            date_display=date_display,
            brief_text=brief.audio_script or brief.markdown_text,
            **common,
        )

        payload: dict = {
            "from": f"KidsNews <{settings.from_email}>",
            "to": [child.delivery_email],
            "subject": f"📰 {child.name}'s Daily Brief — {date_display}",
            "html": html_body,
            "text": text_body,
        }
        if attachments:
            payload["attachments"] = attachments

        result = resend.Emails.send(payload)

        message_id: str = result.get("id", "")
        logger.info("Email sent to %s, message_id=%s", child.delivery_email, message_id)
        return message_id


# ── Helpers ────────────────────────────────────────────────────────────────

def _format_date(date_iso: str) -> str:
    """Convert YYYY-MM-DD to 'Monday, February 23, 2026'."""
    try:
        from datetime import date as date_cls
        d = date_cls.fromisoformat(date_iso)
        return d.strftime("%A, %B %-d, %Y")
    except Exception:
        return date_iso


_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")


def _markdown_to_html(text: str) -> str:
    """Convert a subset of markdown to simple HTML suitable for email."""
    # Escape any existing HTML
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # Horizontal rules
    text = re.sub(r"\n---+\n", "\n<hr style='border:none;border-top:1px solid #e5e7eb;margin:16px 0;'>\n", text)

    # Headings (####, ###, ##) — process deeper levels first to avoid partial matches
    text = re.sub(
        r"^#### (.+)$",
        r"<h4 style='font-size:16px;color:#1e40af;margin:20px 0 6px;font-family:Arial,sans-serif;'>\1</h4>",
        text, flags=re.MULTILINE,
    )
    text = re.sub(
        r"^### (.+)$",
        r"<h3 style='font-size:18px;color:#1e40af;margin:24px 0 8px;font-family:Arial,sans-serif;'>\1</h3>",
        text, flags=re.MULTILINE,
    )
    text = re.sub(
        r"^## (.+)$",
        r"<h2 style='font-size:22px;color:#111827;margin:0 0 16px;font-family:Arial,sans-serif;'>\1</h2>",
        text, flags=re.MULTILINE,
    )

    # Bold
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)

    # Paragraphs — split on blank lines, wrap non-heading lines
    blocks = re.split(r"\n{2,}", text.strip())
    result: list[str] = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        if block.startswith("<h") or block.startswith("<hr"):
            result.append(block)
            continue

        lines = block.split("\n")
        para = " ".join(l.strip() for l in lines if l.strip())

        # Standalone markdown link on its own line → styled "read more" button
        m = _MD_LINK_RE.fullmatch(para)
        if m:
            link_text, url = m.group(1), m.group(2)
            result.append(
                f"<p style='margin:4px 0 20px;'>"
                f"<a href='{url}' style='display:inline-block;color:#2563eb;font-size:14px;"
                f"font-weight:600;text-decoration:none;font-family:Arial,sans-serif;'>"
                f"{link_text}</a>"
                f"</p>"
            )
        else:
            # Convert any inline markdown links within the paragraph
            para = _MD_LINK_RE.sub(
                lambda m: f"<a href='{m.group(2)}' style='color:#2563eb;text-decoration:underline;'>{m.group(1)}</a>",
                para,
            )
            result.append(
                f"<p style='margin:0 0 14px;line-height:1.7;color:#374151;font-size:16px;'>{para}</p>"
            )

    return "\n".join(result)
