"""
Day 3 — EmailSender tests.
Resend API is always mocked; no real emails are sent.
"""
from unittest.mock import MagicMock, patch

import pytest

from kidsnews.database.models import Child
from kidsnews.pipeline.brief_generator import BriefOutput
from kidsnews.pipeline.email_sender import EmailSender, _format_date, _markdown_to_html


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def _make_child(name: str = "Sam", email: str = "sam@test.com") -> Child:
    return Child(
        id=1, parent_id=1, name=name, age=12,
        delivery_email=email,
        topics=["science", "space"],
    )


def _make_brief(markdown: str = "## Good Morning!\n\nToday's news.") -> BriefOutput:
    return BriefOutput(
        markdown_text=markdown,
        audio_script="Good morning and welcome.",
        word_of_day="Orbit",
        word_definition="A curved path around a planet.",
        think_about_it="What would it feel like to be weightless?",
        estimated_read_minutes=6.0,
    )


def _patch_resend(message_id: str = "msg-123"):
    mock_send = MagicMock(return_value={"id": message_id})
    return patch("kidsnews.pipeline.email_sender.resend.Emails.send", mock_send)


# ─────────────────────────────────────────────────────────────
# _format_date
# ─────────────────────────────────────────────────────────────

class TestFormatDate:

    def test_converts_iso_to_readable(self):
        assert _format_date("2026-02-23") == "Monday, February 23, 2026"

    def test_handles_invalid_date_gracefully(self):
        assert _format_date("not-a-date") == "not-a-date"

    def test_includes_year_and_month_name(self):
        result = _format_date("2026-01-01")
        assert "2026" in result
        assert "January" in result

    def test_different_months(self):
        assert "July" in _format_date("2026-07-04")
        assert "December" in _format_date("2025-12-25")


# ─────────────────────────────────────────────────────────────
# _markdown_to_html
# ─────────────────────────────────────────────────────────────

class TestMarkdownToHtml:

    def test_h2_heading_converted(self):
        html = _markdown_to_html("## Hello World")
        assert "<h2" in html
        assert "Hello World" in html

    def test_h3_heading_converted(self):
        html = _markdown_to_html("### Sub-heading")
        assert "<h3" in html
        assert "Sub-heading" in html

    def test_bold_converted_to_strong(self):
        html = _markdown_to_html("This is **bold text** here.")
        assert "<strong>bold text</strong>" in html

    def test_plain_text_wrapped_in_paragraph(self):
        html = _markdown_to_html("Just a plain paragraph.")
        assert "<p" in html
        assert "Just a plain paragraph." in html

    def test_html_characters_escaped(self):
        html = _markdown_to_html("Score < 100 & result > 50")
        assert "&lt;" in html
        assert "&amp;" in html
        assert "&gt;" in html

    def test_horizontal_rule_converted(self):
        html = _markdown_to_html("Before\n\n---\n\nAfter")
        assert "<hr" in html

    def test_multiple_paragraphs_each_wrapped(self):
        html = _markdown_to_html("First paragraph.\n\nSecond paragraph.")
        assert html.count("<p") == 2

    def test_heading_not_wrapped_in_paragraph(self):
        html = _markdown_to_html("## Heading")
        # Should contain h2 tag, not be wrapped in a <p>
        assert "<h2" in html
        # The h2 block should not be inside a <p>
        assert "<p" not in html or html.index("<h2") < html.index("<p") or "<p" not in html


# ─────────────────────────────────────────────────────────────
# EmailSender.send()
# ─────────────────────────────────────────────────────────────

class TestSend:

    def test_returns_message_id(self):
        with _patch_resend("msg-abc") as mock_send:
            result = EmailSender().send(_make_child(), _make_brief(), None, "2026-02-23")
        assert result == "msg-abc"

    def test_sends_to_child_delivery_email(self):
        child = _make_child(email="kid@school.com")
        with _patch_resend() as mock_send:
            EmailSender().send(child, _make_brief(), None, "2026-02-23")
        call_args = mock_send.call_args[0][0]
        assert "kid@school.com" in call_args["to"]

    def test_subject_contains_child_name(self):
        child = _make_child(name="Jordan")
        with _patch_resend() as mock_send:
            EmailSender().send(child, _make_brief(), None, "2026-02-23")
        call_args = mock_send.call_args[0][0]
        assert "Jordan" in call_args["subject"]

    def test_subject_contains_date(self):
        with _patch_resend() as mock_send:
            EmailSender().send(_make_child(), _make_brief(), None, "2026-02-23")
        call_args = mock_send.call_args[0][0]
        assert "2026" in call_args["subject"]

    def test_html_and_text_both_provided(self):
        with _patch_resend() as mock_send:
            EmailSender().send(_make_child(), _make_brief(), None, "2026-02-23")
        call_args = mock_send.call_args[0][0]
        assert "html" in call_args
        assert "text" in call_args

    def test_audio_url_included_in_body_when_provided(self):
        audio_url = "http://example.com/audio.mp3"
        with _patch_resend() as mock_send:
            EmailSender().send(_make_child(), _make_brief(), audio_url, "2026-02-23")
        call_args = mock_send.call_args[0][0]
        combined = call_args.get("html", "") + call_args.get("text", "")
        assert audio_url in combined

    def test_word_of_day_appears_in_body(self):
        brief = _make_brief()
        brief.word_of_day = "Telescope"
        with _patch_resend() as mock_send:
            EmailSender().send(_make_child(), brief, None, "2026-02-23")
        call_args = mock_send.call_args[0][0]
        combined = call_args.get("html", "") + call_args.get("text", "")
        assert "Telescope" in combined

    def test_think_about_it_appears_in_body(self):
        brief = _make_brief()
        brief.think_about_it = "Why is the sky blue?"
        with _patch_resend() as mock_send:
            EmailSender().send(_make_child(), brief, None, "2026-02-23")
        call_args = mock_send.call_args[0][0]
        combined = call_args.get("html", "") + call_args.get("text", "")
        assert "Why is the sky blue?" in combined

    def test_no_audio_url_when_none(self):
        with _patch_resend() as mock_send:
            EmailSender().send(_make_child(), _make_brief(), None, "2026-02-23")
        call_args = mock_send.call_args[0][0]
        # When audio_url is None, template should omit the podcast section
        # (check that some dummy URL doesn't appear in text)
        assert "http" not in call_args.get("text", "") or \
               "LISTEN AS PODCAST" not in call_args.get("text", "")
