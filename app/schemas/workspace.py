"""
Pydantic v2 schemas for User Workspace: Bookmarks, Collections, Notes, Feedback.
"""

from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field


# --- Bookmarks ---
class BookmarkCreate(BaseModel):
    article_id: int


class BookmarkResponse(BaseModel):
    id: int
    user_id: int
    article_id: int
    created_at: datetime
    # Optional preview fields if article is joined
    article_title: Optional[str] = None
    article_url: Optional[str] = None
    article_publisher: Optional[str] = None
    article_published_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# --- Collections ---
class CollectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    description: Optional[str] = None


class CollectionUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=150)
    description: Optional[str] = None


class CollectionArticleAdd(BaseModel):
    article_id: int


class CollectionResponse(BaseModel):
    id: int
    user_id: int
    name: str
    description: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    article_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class CollectionDetailResponse(CollectionResponse):
    articles: list[dict[str, Any]] = Field(default_factory=list)


# --- Notes ---
class NoteCreate(BaseModel):
    article_id: int
    note: str = Field(..., min_length=1)


class NoteUpdate(BaseModel):
    note: str = Field(..., min_length=1)


class NoteResponse(BaseModel):
    id: int
    user_id: int
    article_id: int
    note: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Feedback ---
class FeedbackCreate(BaseModel):
    category: str = Field(..., description="inaccurate_analysis, incorrect_grouping, duplicate_bug, general")
    message: str = Field(..., min_length=1)
    related_resource_id: Optional[int] = None


class FeedbackResponse(BaseModel):
    id: int
    user_id: Optional[int] = None
    category: str
    message: str
    related_resource_id: Optional[int] = None
    status: str
    resolution_notes: Optional[str] = None
    resolved_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
