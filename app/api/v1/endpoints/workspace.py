"""
User Workspace Endpoints: Preferences, Bookmarks, Collections, Notes, Feedback.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select, func, and_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import verify_password
from app.db.session import get_db
from app.api.deps import get_current_user
from app.models.user import User, UserRole, AccountStatus
from app.models.article import Article
from app.services.auth_service import AuthService
from app.models.workspace import (
    UserPreferences,
    UserBookmark,
    UserCollection,
    CollectionArticle,
    UserNote,
    UserFeedback,
)
from app.schemas.user import (
    UserPreferencesResponse,
    UserPreferencesUpdate,
    UserProfileUpdate,
)
from app.schemas.workspace import (
    BookmarkCreate,
    BookmarkResponse,
    CollectionCreate,
    CollectionUpdate,
    CollectionArticleAdd,
    CollectionResponse,
    CollectionDetailResponse,
    NoteCreate,
    NoteUpdate,
    NoteResponse,
    FeedbackCreate,
    FeedbackResponse,
)

router = APIRouter(prefix="/workspace", tags=["User Workspace"])


def _article_publisher_name(art: Optional[Article]) -> Optional[str]:
    if not art:
        return None
    if getattr(art, "source", None) is not None:
        return art.source.name
    return None


# ==============================================================================
# Preferences & Profile
# ==============================================================================

@router.get("/preferences", response_model=UserPreferencesResponse)
def get_preferences(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve personal preferences for current user."""
    pref = db.execute(
        select(UserPreferences).where(UserPreferences.user_id == current_user.id)
    ).scalar_one_or_none()

    if not pref:
        pref = UserPreferences(
            user_id=current_user.id,
            theme="system",
            preferred_language="en",
            timezone="UTC",
            personalization_enabled=True,
            email_notifications=True,
        )
        db.add(pref)
        db.commit()
        db.refresh(pref)

    return pref


@router.put("/preferences", response_model=UserPreferencesResponse)
def update_preferences(
    req: UserPreferencesUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update personal preferences for current user."""
    pref = db.execute(
        select(UserPreferences).where(UserPreferences.user_id == current_user.id)
    ).scalar_one_or_none()

    if not pref:
        pref = UserPreferences(user_id=current_user.id)
        db.add(pref)

    if req.theme is not None:
        pref.theme = req.theme
    if req.preferred_language is not None:
        pref.preferred_language = req.preferred_language
    if req.timezone is not None:
        pref.timezone = req.timezone
    if req.personalization_enabled is not None:
        pref.personalization_enabled = req.personalization_enabled
    if req.email_notifications is not None:
        pref.email_notifications = req.email_notifications

    db.commit()
    db.refresh(pref)
    return pref


@router.put("/profile", status_code=status.HTTP_200_OK)
def update_profile(
    req: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update current user profile info."""
    if req.display_name:
        current_user.display_name = req.display_name
        db.commit()
    return {"message": "Profile updated successfully.", "display_name": current_user.display_name}


# ==============================================================================
# Bookmarks
# ==============================================================================

@router.get("/bookmarks", response_model=List[BookmarkResponse])
def get_bookmarks(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all saved bookmarks for the current user."""
    results = db.execute(
        select(UserBookmark, Article)
        .outerjoin(Article, UserBookmark.article_id == Article.id)
        .where(UserBookmark.user_id == current_user.id)
        .order_by(UserBookmark.created_at.desc())
    ).all()

    bookmarks = []
    for bm, art in results:
        b_dict = BookmarkResponse(
            id=bm.id,
            user_id=bm.user_id,
            article_id=bm.article_id,
            created_at=bm.created_at,
            article_title=art.title if art else None,
            article_url=art.url if art else None,
            article_publisher=_article_publisher_name(art),
            article_published_at=art.published_at if art else None,
        )
        bookmarks.append(b_dict)
    return bookmarks


@router.post("/bookmarks", response_model=BookmarkResponse, status_code=status.HTTP_201_CREATED)
def create_bookmark(
    req: BookmarkCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save an article to user bookmarks."""
    article = db.execute(select(Article).where(Article.id == req.article_id)).scalar_one_or_none()
    if not article:
        raise HTTPException(status_code=404, detail="Article not found.")

    existing = db.execute(
        select(UserBookmark).where(
            UserBookmark.user_id == current_user.id,
            UserBookmark.article_id == req.article_id,
        )
    ).scalar_one_or_none()

    if existing:
        return BookmarkResponse(
            id=existing.id,
            user_id=existing.user_id,
            article_id=existing.article_id,
            created_at=existing.created_at,
            article_title=article.title,
            article_url=article.url,
            article_publisher=_article_publisher_name(article),
            article_published_at=article.published_at,
        )

    bm = UserBookmark(user_id=current_user.id, article_id=req.article_id)
    db.add(bm)
    db.commit()
    db.refresh(bm)

    return BookmarkResponse(
        id=bm.id,
        user_id=bm.user_id,
        article_id=bm.article_id,
        created_at=bm.created_at,
        article_title=article.title,
        article_url=article.url,
        article_publisher=_article_publisher_name(article),
        article_published_at=article.published_at,
    )


@router.delete("/bookmarks/{article_id}", status_code=status.HTTP_200_OK)
def delete_bookmark(
    article_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove an article from bookmarks."""
    bm = db.execute(
        select(UserBookmark).where(
            UserBookmark.user_id == current_user.id,
            UserBookmark.article_id == article_id,
        )
    ).scalar_one_or_none()

    if bm:
        db.delete(bm)
        db.commit()
    return {"message": "Bookmark removed."}


# ==============================================================================
# Collections
# ==============================================================================

@router.get("/collections", response_model=List[CollectionResponse])
def get_collections(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List research collections belonging to the current user."""
    colls = db.execute(
        select(UserCollection)
        .where(UserCollection.user_id == current_user.id)
        .order_by(UserCollection.updated_at.desc())
    ).scalars().all()

    resp = []
    for c in colls:
        count = db.execute(
            select(func.count(CollectionArticle.id)).where(CollectionArticle.collection_id == c.id)
        ).scalar() or 0
        resp.append(CollectionResponse(
            id=c.id,
            user_id=c.user_id,
            name=c.name,
            description=c.description,
            created_at=c.created_at,
            updated_at=c.updated_at,
            article_count=count,
        ))
    return resp


@router.post("/collections", response_model=CollectionResponse, status_code=status.HTTP_201_CREATED)
def create_collection(
    req: CollectionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new research collection."""
    c = UserCollection(
        user_id=current_user.id,
        name=req.name.strip(),
        description=req.description.strip() if req.description else None,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return CollectionResponse(
        id=c.id,
        user_id=c.user_id,
        name=c.name,
        description=c.description,
        created_at=c.created_at,
        updated_at=c.updated_at,
        article_count=0,
    )


@router.get("/collections/{collection_id}", response_model=CollectionDetailResponse)
def get_collection_detail(
    collection_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve collection details and articles inside."""
    c = db.execute(
        select(UserCollection).where(
            UserCollection.id == collection_id,
            UserCollection.user_id == current_user.id,
        )
    ).scalar_one_or_none()

    if not c:
        raise HTTPException(status_code=404, detail="Collection not found.")

    items = db.execute(
        select(CollectionArticle, Article)
        .join(Article, CollectionArticle.article_id == Article.id)
        .where(CollectionArticle.collection_id == c.id)
        .order_by(CollectionArticle.added_at.desc())
    ).all()

    articles_data = []
    for ca, art in items:
        articles_data.append({
            "id": art.id,
            "title": art.title,
            "url": art.url,
            "publisher": _article_publisher_name(art),
            "published_at": art.published_at.isoformat() if art.published_at else None,
            "added_at": ca.added_at.isoformat(),
        })

    return CollectionDetailResponse(
        id=c.id,
        user_id=c.user_id,
        name=c.name,
        description=c.description,
        created_at=c.created_at,
        updated_at=c.updated_at,
        article_count=len(articles_data),
        articles=articles_data,
    )


@router.put("/collections/{collection_id}", response_model=CollectionResponse)
def update_collection(
    collection_id: int,
    req: CollectionUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Rename or update a research collection belonging to the current user."""
    c = db.execute(
        select(UserCollection).where(
            UserCollection.id == collection_id,
            UserCollection.user_id == current_user.id,
        )
    ).scalar_one_or_none()
    if not c:
        raise HTTPException(status_code=404, detail="Collection not found.")
    if req.name is not None:
        c.name = req.name.strip()
    if req.description is not None:
        c.description = req.description.strip()
    db.commit()
    db.refresh(c)
    count = db.execute(
        select(func.count(CollectionArticle.id)).where(CollectionArticle.collection_id == c.id)
    ).scalar() or 0
    return CollectionResponse(
        id=c.id,
        user_id=c.user_id,
        name=c.name,
        description=c.description,
        created_at=c.created_at,
        updated_at=c.updated_at,
        article_count=count,
    )


@router.delete("/collections/{collection_id}", status_code=status.HTTP_200_OK)
def delete_collection(
    collection_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a research collection."""
    c = db.execute(
        select(UserCollection).where(
            UserCollection.id == collection_id,
            UserCollection.user_id == current_user.id,
        )
    ).scalar_one_or_none()

    if not c:
        raise HTTPException(status_code=404, detail="Collection not found.")

    db.delete(c)
    db.commit()
    return {"message": "Collection deleted."}


@router.post("/collections/{collection_id}/articles", status_code=status.HTTP_201_CREATED)
def add_article_to_collection(
    collection_id: int,
    req: CollectionArticleAdd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add an article into a research collection."""
    c = db.execute(
        select(UserCollection).where(
            UserCollection.id == collection_id,
            UserCollection.user_id == current_user.id,
        )
    ).scalar_one_or_none()

    if not c:
        raise HTTPException(status_code=404, detail="Collection not found.")

    existing = db.execute(
        select(CollectionArticle).where(
            CollectionArticle.collection_id == collection_id,
            CollectionArticle.article_id == req.article_id,
        )
    ).scalar_one_or_none()

    if not existing:
        ca = CollectionArticle(collection_id=collection_id, article_id=req.article_id)
        db.add(ca)
        db.commit()

    return {"message": "Article added to collection."}


@router.delete("/collections/{collection_id}/articles/{article_id}", status_code=status.HTTP_200_OK)
def remove_article_from_collection(
    collection_id: int,
    article_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove an article from a collection."""
    c = db.execute(
        select(UserCollection).where(
            UserCollection.id == collection_id,
            UserCollection.user_id == current_user.id,
        )
    ).scalar_one_or_none()

    if not c:
        raise HTTPException(status_code=404, detail="Collection not found.")

    ca = db.execute(
        select(CollectionArticle).where(
            CollectionArticle.collection_id == collection_id,
            CollectionArticle.article_id == article_id,
        )
    ).scalar_one_or_none()

    if ca:
        db.delete(ca)
        db.commit()

    return {"message": "Article removed from collection."}


# ==============================================================================
# Notes
# ==============================================================================

@router.get("/notes", response_model=List[NoteResponse])
def get_all_my_notes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all private notes belonging strictly to the authenticated user."""
    return db.execute(
        select(UserNote)
        .where(UserNote.user_id == current_user.id)
        .order_by(UserNote.created_at.desc())
    ).scalars().all()


@router.get("/notes/article/{article_id}", response_model=List[NoteResponse])
def get_article_notes(
    article_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get all private notes created by user for an article."""
    notes = db.execute(
        select(UserNote).where(
            UserNote.user_id == current_user.id,
            UserNote.article_id == article_id,
        ).order_by(UserNote.created_at.desc())
    ).scalars().all()
    return notes


@router.post("/notes", response_model=NoteResponse, status_code=status.HTTP_201_CREATED)
def create_note(
    req: NoteCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a private note attached to an article."""
    note = UserNote(
        user_id=current_user.id,
        article_id=req.article_id,
        note=req.note.strip(),
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


@router.put("/notes/{note_id}", response_model=NoteResponse)
def update_note(
    note_id: int,
    req: NoteUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update a private note."""
    note = db.execute(
        select(UserNote).where(
            UserNote.id == note_id,
            UserNote.user_id == current_user.id,
        )
    ).scalar_one_or_none()

    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")

    note.note = req.note.strip()
    db.commit()
    db.refresh(note)
    return note


@router.delete("/notes/{note_id}", status_code=status.HTTP_200_OK)
def delete_note(
    note_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a private note."""
    note = db.execute(
        select(UserNote).where(
            UserNote.id == note_id,
            UserNote.user_id == current_user.id,
        )
    ).scalar_one_or_none()

    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")

    db.delete(note)
    db.commit()
    return {"message": "Note deleted."}


# ==============================================================================
# Feedback
# ==============================================================================

@router.post("/feedback", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
def submit_feedback(
    req: FeedbackCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Submit user feedback, bug report, or bias correction."""
    fb = UserFeedback(
        user_id=current_user.id,
        category=req.category,
        message=req.message.strip(),
        related_resource_id=req.related_resource_id,
        status="pending",
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return fb


@router.get("/feedback/my", response_model=List[FeedbackResponse])
def get_my_feedback(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List submitted feedback for the current user."""
    items = db.execute(
        select(UserFeedback).where(UserFeedback.user_id == current_user.id).order_by(UserFeedback.created_at.desc())
    ).scalars().all()
    return items


# ==============================================================================
# Personal Data Export & Account Deletion (Privacy Rights)
# ==============================================================================

class AccountDeleteRequest(BaseModel):
    password: Optional[str] = Field(None, min_length=1, max_length=128)
    confirm_text: str = Field(..., description="Must equal 'DELETE'")


@router.get("/export", status_code=status.HTTP_200_OK)
def export_my_data(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Export all personal data belonging strictly to the authenticated user.
    Never exposes password hashes, MFA secrets, or other users' resources.
    """
    pref = db.execute(
        select(UserPreferences).where(UserPreferences.user_id == current_user.id)
    ).scalar_one_or_none()
    bookmarks = db.execute(
        select(UserBookmark, Article)
        .outerjoin(Article, UserBookmark.article_id == Article.id)
        .where(UserBookmark.user_id == current_user.id)
        .order_by(UserBookmark.created_at.desc())
    ).all()
    collections = db.execute(
        select(UserCollection).where(UserCollection.user_id == current_user.id)
    ).scalars().all()
    notes = db.execute(
        select(UserNote).where(UserNote.user_id == current_user.id)
    ).scalars().all()
    feedback = db.execute(
        select(UserFeedback).where(UserFeedback.user_id == current_user.id)
    ).scalars().all()

    exported_collections = []
    for c in collections:
        c_articles = db.execute(
            select(CollectionArticle.article_id, CollectionArticle.added_at).where(
                CollectionArticle.collection_id == c.id
            )
        ).all()
        exported_collections.append({
            "id": c.id,
            "name": c.name,
            "description": c.description,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "articles": [
                {"article_id": aid, "added_at": added.isoformat() if added else None}
                for aid, added in c_articles
            ],
        })

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "id": current_user.id,
            "email": current_user.email,
            "display_name": current_user.display_name,
            "role": current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role),
            "account_status": current_user.account_status.value if hasattr(current_user.account_status, "value") else str(current_user.account_status),
            "auth_provider": current_user.auth_provider,
            "mfa_enabled": bool(current_user.mfa_enabled),
            "created_at": current_user.created_at.isoformat() if current_user.created_at else None,
            "last_login_at": current_user.last_login_at.isoformat() if current_user.last_login_at else None,
        },
        "preferences": {
            "theme": pref.theme,
            "preferred_language": pref.preferred_language,
            "timezone": pref.timezone,
            "personalization_enabled": pref.personalization_enabled,
            "email_notifications": pref.email_notifications,
        } if pref else None,
        "bookmarks": [
            {
                "id": bm.id,
                "article_id": bm.article_id,
                "article_title": art.title if art else None,
                "article_url": art.url if art else None,
                "created_at": bm.created_at.isoformat() if bm.created_at else None,
            }
            for bm, art in bookmarks
        ],
        "collections": exported_collections,
        "notes": [
            {
                "id": n.id,
                "article_id": n.article_id,
                "note": n.note,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in notes
        ],
        "feedback": [
            {
                "id": f.id,
                "category": f.category,
                "message": f.message,
                "status": f.status,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in feedback
        ],
    }


@router.delete("/account", status_code=status.HTTP_200_OK)
def delete_my_account(
    req: AccountDeleteRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Permanently delete the authenticated user's own account and private workspace data.
    Requires explicit 'DELETE' confirmation and password check for local accounts.
    Blocks deletion if the user is the last active administrator.
    """
    if req.confirm_text.strip() != "DELETE":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirmation text must be exactly 'DELETE'.",
        )

    if (current_user.auth_provider or "local") == "local":
        if not req.password or not verify_password(req.password, current_user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password verification failed.",
            )

    if current_user.role == UserRole.ADMIN or str(current_user.role) == "ADMIN":
        other_admins = db.execute(
            select(func.count(User.id)).where(
                User.role == UserRole.ADMIN,
                User.account_status == AccountStatus.ACTIVE,
                User.id != current_user.id,
            )
        ).scalar() or 0
        if other_admins == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot delete the last active administrator account.",
            )

    AuthService.revoke_all_user_sessions(db, current_user.id)
    db.delete(current_user)
    db.commit()
    response.delete_cookie(key=settings.REFRESH_COOKIE_NAME, path="/")
    response.delete_cookie(key=settings.CSRF_COOKIE_NAME, path="/")
    return {"message": "Account and personal workspace data deleted successfully."}
