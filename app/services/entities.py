"""
Canonical Entity and Alias Resolution Service.

Responsible for:
1. Canonical Entity record lookup and creation.
2. Entity Alias record management and relationships.
3. Case-insensitive and normalized alias matching.
4. Context-aware alias resolution (e.g. resolving 'Supreme Court' to 'Supreme Court of India'
   when context contains Indian geographic/institutional references, or 'Supreme Court of the United States'
   when US context is present, or leaving unresolved/generic when ambiguous).
5. Known prominent aliases:
   - RBI -> Reserve Bank of India (ORGANIZATION)
   - PM Modi, Modi -> Narendra Modi (PERSON)
   - US, U.S., USA -> United States (LOCATION)
   - Fed -> Federal Reserve (ORGANIZATION)
   - ECB -> European Central Bank (ORGANIZATION)
   - CJI -> Chief Justice of India (PERSON)
6. Duplicate entity prevention using SAVEPOINTS (nested transactions) and unique indexes.
7. Tracking original mentions and resolution confidence.
"""

from datetime import datetime, timezone
import logging
import re
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.entity import Entity
from app.models.entity_alias import EntityAlias

logger = logging.getLogger(__name__)

# Dictionary of high-confidence canonical entities and their standard aliases
# Format: (canonical_name, entity_type, description): [aliases]
KNOWN_CANONICAL_ENTITIES: List[Tuple[Tuple[str, str, str], List[str]]] = [
    (
        ("Reserve Bank of India", "ORGANIZATION", "Central banking institution of India"),
        ["RBI", "R.B.I.", "Reserve Bank"],
    ),
    (
        ("Narendra Modi", "PERSON", "Prime Minister of India"),
        ["PM Modi", "Modi", "Prime Minister Modi", "N. Modi"],
    ),
    (
        ("United States", "LOCATION", "Federal republic in North America"),
        ["US", "U.S.", "USA", "U.S.A.", "United States of America", "America"],
    ),
    (
        ("Federal Reserve", "ORGANIZATION", "Central banking system of the United States"),
        ["Fed", "The Fed", "U.S. Federal Reserve", "Federal Reserve System"],
    ),
    (
        ("European Central Bank", "ORGANIZATION", "Central bank for the euro in the European Union"),
        ["ECB", "E.C.B."],
    ),
    (
        ("United Nations", "ORGANIZATION", "Intergovernmental organization"),
        ["UN", "U.N.", "UNO", "United Nations Organization"],
    ),
    (
        ("Supreme Court of India", "ORGANIZATION", "Supreme judicial authority of India"),
        ["SCI", "Apex Court of India"],
    ),
    (
        ("Supreme Court of the United States", "ORGANIZATION", "Highest court in the federal judiciary of the United States"),
        ["SCOTUS", "US Supreme Court"],
    ),
    (
        ("Jerome Powell", "PERSON", "Chair of the Federal Reserve"),
        ["Chair Powell", "Chairman Powell", "Jerome H. Powell"],
    ),
]

# Ambiguous alias rules mapping alias -> (context_regex, canonical_name)
CONTEXTUAL_ALIASES: Dict[str, List[Tuple[re.Pattern, str]]] = {
    "supreme court": [
        (re.compile(r'\b(india|delhi|mumbai|cji|modi|parliament|rupee|hindu|lok sabha|rajya sabha)\b', re.IGNORECASE), "Supreme Court of India"),
        (re.compile(r'\b(us|u\.s\.|usa|washington|congress|biden|constitution|federal|america)\b', re.IGNORECASE), "Supreme Court of the United States"),
    ],
    "high court": [
        (re.compile(r'\b(delhi|bombay|madras|calcutta|karnataka|kerala|india)\b', re.IGNORECASE), "High Court of India"),
    ],
}


def normalize_text(text: str) -> str:
    """Removes excess whitespace and lowercases string for comparison."""
    return re.sub(r'\s+', ' ', text.strip()).lower()


class EntityAliasService:
    """
    Manages entity creation, canonical matching, alias association,
    and context-aware resolution.
    """

    def find_entity_by_canonical_name(self, db: Session, name: str) -> Optional[Entity]:
        """Finds entity by exact canonical name, case-insensitively."""
        clean_name = name.strip()
        # Direct lookup first
        ent = db.query(Entity).filter(Entity.name == clean_name).first()
        if ent:
            return ent
        # Case-insensitive lookup
        return db.query(Entity).filter(Entity.name.ilike(clean_name)).first()

    def find_entity_by_alias(self, db: Session, alias_text: str) -> Optional[Entity]:
        """Looks up entity via the entity_aliases table."""
        clean_alias = alias_text.strip()
        alias_record = (
            db.query(EntityAlias)
            .options(joinedload(EntityAlias.entity))
            .filter(EntityAlias.alias.ilike(clean_alias))
            .first()
        )
        if alias_record and alias_record.entity:
            return alias_record.entity
        return None

    def resolve_entity(
        self,
        db: Session,
        raw_mention: str,
        entity_type: str = "CONCEPT",
        context_text: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Tuple[Entity, float, bool]:
        """
        Resolves a raw entity mention to its canonical Entity.
        
        Returns:
            Tuple of:
            - Entity: Canonical ORM entity record
            - confidence: float (0.0 to 1.0)
            - is_alias_match: bool (True if resolved via alias / context rule)
        """
        mention_clean = raw_mention.strip()
        mention_norm = normalize_text(mention_clean)

        # 1. Check if raw mention is directly a canonical entity name
        direct_canonical = self.find_entity_by_canonical_name(db, mention_clean)
        if direct_canonical:
            return direct_canonical, 0.98, False

        # 2. Check ambiguous / context-dependent aliases first
        if mention_norm in CONTEXTUAL_ALIASES and context_text:
            rules = CONTEXTUAL_ALIASES[mention_norm]
            for pattern, target_canonical in rules:
                if pattern.search(context_text):
                    canonical = self.get_or_create_canonical_entity(
                        db,
                        name=target_canonical,
                        entity_type=entity_type,
                        description=f"Context-resolved entity for '{mention_clean}'",
                    )
                    # Ensure alias link exists
                    self.add_alias_if_not_exists(db, canonical.id, mention_clean)
                    return canonical, 0.92, True

        # 3. Check hardcoded / known canonical alias dictionary
        for (can_name, can_type, can_desc), aliases in KNOWN_CANONICAL_ENTITIES:
            # Check canonical name match
            if normalize_text(can_name) == mention_norm:
                canonical = self.get_or_create_canonical_entity(
                    db, name=can_name, entity_type=can_type, description=can_desc
                )
                return canonical, 0.98, False

            # Check alias list match
            for al in aliases:
                if normalize_text(al) == mention_norm:
                    canonical = self.get_or_create_canonical_entity(
                        db, name=can_name, entity_type=can_type, description=can_desc
                    )
                    self.add_alias_if_not_exists(db, canonical.id, al)
                    if al != mention_clean:
                        self.add_alias_if_not_exists(db, canonical.id, mention_clean)
                    return canonical, 0.95, True

        # 4. Check existing EntityAlias database records
        db_alias_entity = self.find_entity_by_alias(db, mention_clean)
        if db_alias_entity:
            return db_alias_entity, 0.90, True

        # 5. Not resolved to any existing alias: Create or return canonical entity with this name
        canonical = self.get_or_create_canonical_entity(
            db,
            name=mention_clean,
            entity_type=entity_type,
            description=description or f"Auto-extracted entity ({entity_type})",
        )
        return canonical, 0.80, False

    def get_or_create_canonical_entity(
        self,
        db: Session,
        name: str,
        entity_type: str,
        description: Optional[str] = None,
    ) -> Entity:
        """
        Safe get-or-create using SAVEPOINT transaction isolation to prevent race condition crashes.
        """
        clean_name = name.strip()
        existing = self.find_entity_by_canonical_name(db, clean_name)
        if existing:
            return existing

        try:
            with db.begin_nested():
                entity = Entity(
                    name=clean_name,
                    entity_type=entity_type,
                    description=description or f"Canonical entity ({entity_type})",
                    created_at=datetime.now(timezone.utc),
                )
                db.add(entity)
                db.flush()
            return entity
        except IntegrityError:
            # Another concurrent insert occurred
            existing = self.find_entity_by_canonical_name(db, clean_name)
            if existing is None:
                raise
            return existing

    def add_alias_if_not_exists(self, db: Session, entity_id: int, alias_text: str) -> Optional[EntityAlias]:
        """Associates an alias string with a canonical entity if not already present."""
        clean_alias = alias_text.strip()
        existing = (
            db.query(EntityAlias)
            .filter(EntityAlias.entity_id == entity_id, EntityAlias.alias.ilike(clean_alias))
            .first()
        )
        if existing:
            return existing

        try:
            with db.begin_nested():
                alias_rec = EntityAlias(
                    entity_id=entity_id,
                    alias=clean_alias,
                    created_at=datetime.now(timezone.utc),
                )
                db.add(alias_rec)
                db.flush()
            return alias_rec
        except IntegrityError:
            return (
                db.query(EntityAlias)
                .filter(EntityAlias.entity_id == entity_id, EntityAlias.alias.ilike(clean_alias))
                .first()
            )


_alias_service: Optional[EntityAliasService] = None


def get_entity_alias_service() -> EntityAliasService:
    global _alias_service
    if _alias_service is None:
        _alias_service = EntityAliasService()
    return _alias_service


def find_entity(db: Session, name: str) -> Optional[Entity]:
    """Returns the entity with this exact or case-insensitive name, or None."""
    return get_entity_alias_service().find_entity_by_canonical_name(db, name)


def get_or_create_entity(db: Session, name: str, entity_type: str, description: str) -> Entity:
    """
    Returns the entity with this name, creating it when it does not exist yet.
    Safe against concurrent inserts.
    """
    return get_entity_alias_service().get_or_create_canonical_entity(
        db, name=name, entity_type=entity_type, description=description
    )

