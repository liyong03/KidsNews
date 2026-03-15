import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from openai import OpenAI

from kidsnews.config import settings

logger = logging.getLogger(__name__)

MAX_TTS_CHARS = 4000  # OpenAI TTS limit is 4096; stay safely under


class PodcastGenerator:
    """Converts a text script to an MP3 file using OpenAI TTS."""

    def __init__(self, client: OpenAI | None = None):
        self.client = client or OpenAI(api_key=settings.openai_api_key)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate(self, audio_script: str, child_id: int, date: str) -> str:
        """Synthesise audio_script and save as MP3. Returns the file path."""
        chunks = self._chunk_text(audio_script)
        with ThreadPoolExecutor(max_workers=min(len(chunks), 4)) as pool:
            audio_parts = list(pool.map(self._synthesize_chunk, chunks))
        audio_bytes = b"".join(audio_parts)

        path = Path(settings.audio_dir) / f"{child_id}_{date}.mp3"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(audio_bytes)
        logger.info("Podcast saved: %s (%d bytes)", path, len(audio_bytes))
        return str(path)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _chunk_text(text: str, max_chars: int = MAX_TTS_CHARS) -> list[str]:
        """Split text at paragraph boundaries so each chunk ≤ max_chars."""
        if len(text) <= max_chars:
            return [text]

        paragraphs = text.split("\n\n")
        chunks: list[str] = []
        current = ""

        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
            # +2 accounts for the \n\n separator
            if current and len(current) + len(para) + 2 > max_chars:
                chunks.append(current)
                current = para
            else:
                current = (current + "\n\n" + para).strip() if current else para

        if current:
            chunks.append(current)

        return chunks

    def _synthesize_chunk(self, text: str) -> bytes:
        response = self.client.audio.speech.create(
            model="tts-1",
            voice=settings.tts_voice,
            input=text,
        )
        return response.content
