"""
Day 3 — PodcastGenerator tests.
The OpenAI client is always mocked; no API calls are made.
"""
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from kidsnews.pipeline.podcast_generator import PodcastGenerator, MAX_TTS_CHARS


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def _make_mock_client(audio_content: bytes = b"FAKE_AUDIO") -> MagicMock:
    """Return a mock OpenAI client whose TTS response has .content."""
    mock_response = MagicMock()
    mock_response.content = audio_content
    mock_client = MagicMock()
    mock_client.audio.speech.create.return_value = mock_response
    return mock_client


# ─────────────────────────────────────────────────────────────
# _chunk_text
# ─────────────────────────────────────────────────────────────

class TestChunkText:

    def test_short_text_returned_as_single_chunk(self):
        chunks = PodcastGenerator._chunk_text("Hello world.", max_chars=100)
        assert chunks == ["Hello world."]

    def test_text_at_exactly_max_chars_is_single_chunk(self):
        text = "a" * MAX_TTS_CHARS
        assert len(PodcastGenerator._chunk_text(text)) == 1

    def test_long_text_split_at_paragraph_boundaries(self):
        para = "a" * 2000
        text = f"{para}\n\n{para}\n\n{para}"  # 3 paragraphs ~6000 chars
        chunks = PodcastGenerator._chunk_text(text, max_chars=MAX_TTS_CHARS)
        assert len(chunks) > 1
        for chunk in chunks:
            assert len(chunk) <= MAX_TTS_CHARS

    def test_empty_paragraphs_skipped(self):
        text = "Paragraph one.\n\n\n\nParagraph two."
        chunks = PodcastGenerator._chunk_text(text, max_chars=1000)
        assert len(chunks) == 1
        assert "Paragraph one." in chunks[0]
        assert "Paragraph two." in chunks[0]

    def test_single_paragraph_exceeding_limit_kept_as_one_chunk(self):
        # A single paragraph with no breaks — cannot split further
        text = "a" * 5000
        chunks = PodcastGenerator._chunk_text(text, max_chars=4000)
        assert len(chunks) == 1

    def test_returns_list_of_strings(self):
        chunks = PodcastGenerator._chunk_text("Hello.", max_chars=100)
        assert isinstance(chunks, list)
        assert all(isinstance(c, str) for c in chunks)

    def test_two_paragraphs_within_limit_combined(self):
        para = "Short paragraph."
        text = f"{para}\n\n{para}"
        chunks = PodcastGenerator._chunk_text(text, max_chars=1000)
        assert len(chunks) == 1
        assert para in chunks[0]

    def test_chunk_boundaries_respect_paragraph_structure(self):
        # 3 paragraphs of 1500 chars each; max is 2500 → should split into 2 chunks
        para = "b" * 1500
        text = f"{para}\n\n{para}\n\n{para}"
        chunks = PodcastGenerator._chunk_text(text, max_chars=2500)
        # First two paragraphs fit (1500 + 2 + 1500 = 3002 > 2500), so splits as 1 + 1 + 1 or 1 + 2
        assert all(len(c) <= 2500 for c in chunks)


# ─────────────────────────────────────────────────────────────
# generate()
# ─────────────────────────────────────────────────────────────

class TestGenerate:

    def test_calls_tts_api(self, tmp_path):
        client = _make_mock_client()
        gen = PodcastGenerator(client=client)
        with patch("kidsnews.pipeline.podcast_generator.settings") as mock_settings:
            mock_settings.tts_voice = "nova"
            mock_settings.audio_dir = str(tmp_path)
            gen.generate("Hello, welcome to today's brief.", child_id=1, date="2026-02-23")
        client.audio.speech.create.assert_called_once()

    def test_returns_mp3_file_path(self, tmp_path):
        client = _make_mock_client()
        gen = PodcastGenerator(client=client)
        with patch("kidsnews.pipeline.podcast_generator.settings") as mock_settings:
            mock_settings.tts_voice = "nova"
            mock_settings.audio_dir = str(tmp_path)
            path = gen.generate("Short script.", child_id=5, date="2026-02-23")
        assert path.endswith("5_2026-02-23.mp3")

    def test_file_written_to_disk(self, tmp_path):
        audio_bytes = b"FAKE_AUDIO_DATA"
        client = _make_mock_client(audio_content=audio_bytes)
        gen = PodcastGenerator(client=client)
        with patch("kidsnews.pipeline.podcast_generator.settings") as mock_settings:
            mock_settings.tts_voice = "nova"
            mock_settings.audio_dir = str(tmp_path)
            path = gen.generate("Hello.", child_id=1, date="2026-02-23")
        assert Path(path).read_bytes() == audio_bytes

    def test_multi_chunk_audio_concatenated(self, tmp_path):
        """When script requires multiple chunks, audio bytes are all joined."""
        client = _make_mock_client(audio_content=b"CHUNK")
        gen = PodcastGenerator(client=client)
        # Force chunking: 3 paragraphs of 2000 chars each
        para = "x" * 2000
        long_script = f"{para}\n\n{para}\n\n{para}"
        with patch("kidsnews.pipeline.podcast_generator.settings") as mock_settings:
            mock_settings.tts_voice = "nova"
            mock_settings.audio_dir = str(tmp_path)
            path = gen.generate(long_script, child_id=1, date="2026-02-23")

        call_count = client.audio.speech.create.call_count
        assert call_count > 1
        assert Path(path).read_bytes() == b"CHUNK" * call_count

    def test_correct_voice_used(self, tmp_path):
        client = _make_mock_client()
        gen = PodcastGenerator(client=client)
        with patch("kidsnews.pipeline.podcast_generator.settings") as mock_settings:
            mock_settings.tts_voice = "shimmer"
            mock_settings.audio_dir = str(tmp_path)
            gen.generate("Test.", child_id=1, date="2026-02-23")
        call_kwargs = client.audio.speech.create.call_args.kwargs
        assert call_kwargs["voice"] == "shimmer"

    def test_output_directory_created_if_missing(self, tmp_path):
        nested_dir = str(tmp_path / "deeply" / "nested" / "audio")
        client = _make_mock_client()
        gen = PodcastGenerator(client=client)
        with patch("kidsnews.pipeline.podcast_generator.settings") as mock_settings:
            mock_settings.tts_voice = "nova"
            mock_settings.audio_dir = nested_dir
            path = gen.generate("Hello.", child_id=1, date="2026-02-23")
        assert Path(path).exists()
