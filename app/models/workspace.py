"""
User Workspace and Personalization Models.

Defines:
- UserPreferences (theme, notification settings, language)
- UserBookmark (private saved articles)
- UserCollection (research folders/binders)
- CollectionArticle (many-to-many relationship)
- UserNote (private annotations attached to articles)
- UserFeedback (user feedback and error reports)
"""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.db.base import Base


class UserPreferences(Base):
    """
    USER_PREFERENCES Table.
    Stores personalization options and display settings for an individual user.
    """
    __tablename__ = "user_preferences"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    theme = Column(String(50), default="system", nullable=False, server_default="system")
    preferred_language = Column(String(10), default="en", nullable=False, server_default="en")
    timezone = Column(String(50), default="UTC", nullable=False, server_default="UTC")
    personalization_enabled = Column(Boolean, default=True, nullable=False, server_default="true")
    email_notifications = Column(Boolean, default=True, nullable=False, server_default="true")
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    user = relationship("User", back_populates="preferences")


class UserBookmark(Base):
    """
    USER_BOOKMARKS Table.
    Stores private bookmarked articles for a user.
    """
    __tablename__ = "user_bookmarks"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    article_id = Column(
        Integer,
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("user_id", "article_id", name="uq_user_bookmarks_user_article"),
    )

    user = relationship("User", back_populates="bookmarks")
    article = relationship("Article")


class UserCollection(Base):
    """
    USER_COLLECTIONS Table.
    Stores user-created thematic research folders.
    """
    __tablename__ = "user_collections"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    user = relationship("User", back_populates="collections")
    articles = relationship("CollectionArticle", back_populates="collection", cascade="all, delete-orphan")


class CollectionArticle(Base):
    """
    COLLECTION_ARTICLES Table.
    Associates articles with a user research collection.
    """
    __tablename__ = "collection_articles"

    id = Column(Integer, primary_key=True, index=True)
    collection_id = Column(
        Integer,
        ForeignKey("user_collections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    article_id = Column(
        Integer,
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    added_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("collection_id", "article_id", name="uq_collection_articles_coll_art"),
    )

    collection = relationship("UserCollection", back_populates="articles")
    article = relationship("Article")


class UserNote(Base):
    """
    USER_NOTES Table.
    Stores private research notes written by a user for a specific article.
    """
    __tablename__ = "user_notes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    article_id = Column(
        Integer,
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    note = Column(Text, nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    user = relationship("User", back_populates="notes")
    article = relationship("Article")


class UserFeedback(Base):
    """
    USER_FEEDBACK Table.
    Stores user-submitted corrections, feedback, or report inaccuracies.
    """
    __tablename__ = "user_feedback"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    category = Column(String(50), nullable=False)  # 'inaccurate_analysis', 'incorrect_grouping', 'duplicate_bug', 'general'
    message = Column(Text, nullable=False)
    related_resource_id = Column(Integer, nullable=True)  # article_id, event_id, etc.
    status = Column(String(30), default="pending", nullable=False, server_default="pending")  # 'pending', 'investigating', 'resolved', 'dismissed'
    resolution_notes = Column(Text, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    user = relationship("User", back_populates="feedback")
