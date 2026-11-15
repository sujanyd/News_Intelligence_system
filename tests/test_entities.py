"""
Tests for the shared get_or_create_entity helper.

Regression: two articles that mention the same new name, analysed at the same
moment, both inserted the entity; the second request crashed with a
unique-constraint error on ix_entities_name (HTTP 500).
"""

from sqlalchemy.orm import Session

import app.services.entities as entities_module
from app.models.entity import Entity
from app.models.news_source import NewsSource
from app.services.entities import get_or_create_entity


# Each test uses its own name: committed rows are not rolled back between tests

def test_creates_a_new_entity_once(db_session: Session):
    first = get_or_create_entity(db_session, "Orvan Telluric", "PERSON", "test")
    second = get_or_create_entity(db_session, "Orvan Telluric", "PERSON", "test")
    assert first.id == second.id
    assert db_session.query(Entity).filter(Entity.name == "Orvan Telluric").count() == 1


def test_reuses_the_entity_another_request_just_inserted(db_session: Session, monkeypatch):
    # Another request already inserted the name...
    other = Entity(name="Kellendra Quoss", entity_type="PERSON", description="other request")
    db_session.add(other)
    db_session.commit()

    # ...but this request looked before that insert was visible: the first lookup misses
    real_find = entities_module.find_entity
    lookups = []

    def find_that_misses_once(db, name):
        lookups.append(name)
        return None if len(lookups) == 1 else real_find(db, name)

    monkeypatch.setattr(entities_module, "find_entity", find_that_misses_once)

    entity = get_or_create_entity(db_session, "Kellendra Quoss", "PERSON", "this request")

    # No crash: the other request's entity is reused, and no second row exists
    assert entity.id == other.id
    assert db_session.query(Entity).filter(Entity.name == "Kellendra Quoss").count() == 1

    # Only the failed insert was undone: the session still works for the rest of the request
    db_session.add(NewsSource(name="Entity Race Still Works", base_url="https://still-works.example"))
    db_session.commit()
    assert db_session.query(NewsSource).filter(NewsSource.name == "Entity Race Still Works").count() == 1
