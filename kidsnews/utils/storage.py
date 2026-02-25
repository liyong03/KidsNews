from pathlib import Path

from kidsnews.config import settings


def save_audio(audio_bytes: bytes, child_id: int, date: str) -> str:
    """Write audio bytes to the configured audio directory. Returns the file path."""
    audio_dir = Path(settings.audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)
    path = audio_dir / f"{child_id}_{date}.mp3"
    path.write_bytes(audio_bytes)
    return str(path)


def audio_path_for(child_id: int, date: str) -> str:
    """Return the expected file path for a child's audio brief (may not exist yet)."""
    return str(Path(settings.audio_dir) / f"{child_id}_{date}.mp3")
