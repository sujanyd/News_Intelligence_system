"""
Shared helper for canonical ENTITY records.

Entity names are unique (ix_entities_name). When two articles that mention the
same new name are analysed at the same moment, both requests can see "not there
yet" and both insert it; the second insert then fails with a unique-constraint
error. get_or_create_entity handles that case by reusing the entity the other
request created.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.entity import Entity


def find_entity(db: Session, name: str) -> Optional[Entity]:
    """Returns the entity with this exact name, or None."""
    return db.query(Entity).filter(Entity.name == name).first()


def get_or_create_entity(db: Session, name: str, entity_type: str, description: str) -> Entity:
    """
    Returns the entity with this name, creating it when it does not exist yet.

    The insert runs in a SAVEPOINT (begin_nested), so if another request inserted
    the same name first, only this insert is undone and the rest of the caller's
    work in the session is kept.
    """
    entity = find_entity(db, name)
    if entity is not None:
        return entity

    try:
        with db.begin_nested():
            entity = Entity(
                name=name,
                entity_type=entity_type,
                description=description,
                created_at=datetime.now(timezone.utc),
            )
            db.add(entity)
            db.flush()
        return entity
    except IntegrityError:
        # Another request created it at the same moment: use that one
        existing = find_entity(db, name)
        if existing is None:
            raise
        return existing
