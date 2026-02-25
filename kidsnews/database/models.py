from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Parent:
    id: int
    email: str
    full_name: str
    created_at: str
    is_active: bool = True


@dataclass
class Child:
    id: int
    parent_id: int
    name: str
    age: int
    delivery_email: str
    timezone: str = "America/New_York"
    is_active: bool = True
    created_at: str = ""
    topics: list[str] = field(default_factory=list)  # topic slugs


@dataclass
class Topic:
    id: int
    slug: str
    label: str


@dataclass
class RawArticle:
    id: int
    news_api_id: str
    topic_slug: str
    title: str
    url: str
    source_name: str = ""
    published_at: str = ""
    content_snippet: str = ""
    fetched_at: str = ""


@dataclass
class EditorialRating:
    raw_article_id: int
    is_safe: bool
    age_score: int          # 1–5
    simplified_headline: str = ""
    flag_reason: Optional[str] = None


@dataclass
class Delivery:
    child_id: int
    delivery_date: str
    status: str = "pending"  # pending | generating | sent | failed | skipped
    id: Optional[int] = None
    brief_text: Optional[str] = None
    audio_file_path: Optional[str] = None
    email_message_id: Optional[str] = None
    error_message: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
