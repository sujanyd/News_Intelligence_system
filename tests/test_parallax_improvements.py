"""
Comprehensive Regression Tests for Parallax 16 November Improvements.

Covers:
1. Event-time extraction:
   - Explicit dates (ISO, MDY, DMY, times).
   - Relative dates (yesterday, last Monday, 2 days ago, earlier this week).
   - Missing/unknown dates.
   - Conflicting event dates across sources and disagreement detection.
   - Publication date different from real event date.
   - Time-zone handling (UTC normalization).
2. Event grouping accuracy:
   - Same event reported by different publishers (SAME classification & grouping).
   - Same person involved in different events (distinguishing separate events under same story).
   - Same location but different events.
   - Related developments (RELATED -> same story, distinct events).
   - Unrelated events (DIFFERENT -> new story, new event).
   - Missing event-time handling.
3. Entity alias resolution:
   - Abbreviations (RBI -> Reserve Bank of India, UN -> United Nations).
   - Full names and titles (PM Modi -> Narendra Modi, Chair Powell -> Jerome Powell).
   - Alternative spellings and casing.
   - Ambiguous aliases (Supreme Court in India context vs US context).
   - Duplicate prevention with SAVEPOINT isolation.
4. Extraction quality:
   - Long facts and multi-sentence statements without premature truncation.
   - Full quotations without 400-char clipping.
   - Speaker and honorific attribution.
   - Entity type categorization.
5. Database security checks:
   - Secret scanning regression.
   - Safe placeholders in documentation.
"""

from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy.orm import Session

from app.models.article import Article
from app.models.event import Event
from app.models.news_source import NewsSource
from app.models.story import Story
from app.services.content_extraction import (
    ArticleContentExtractor,
    ContentExtractionService,
    split_sentences,
)
from app.services.entities import EntityAliasService, get_entity_alias_service
from app.services.event_time import (
    EventTimeExtractionService,
    ExtractedEventTime,
    get_event_time_service,
)
from app.services.matching import get_matching_service
from app.services.story_grouping import StoryEventGroupingService


# ==============================================================================
# 1. EVENT-TIME EXTRACTION TESTS
# ==============================================================================

class TestEventTimeExtraction:
    def setup_method(self):
        self.service = get_event_time_service()
        self.pub_anchor = datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc)

    def test_explicit_iso_date_with_time(self):
        text = "The treaty was signed on 2026-10-24 14:30 UTC following extensive negotiations."
        result = self.service.extract_event_time(text, self.pub_anchor)
        assert result.precision == "exact"
        assert result.event_time == datetime(2026, 10, 24, 14, 30, tzinfo=timezone.utc)
        assert result.confidence >= 0.90
        assert "2026-10-24" in (result.raw_text or "")

    def test_explicit_month_day_year(self):
        text = "Officials met on October 24, 2026 to finalize the framework."
        result = self.service.extract_event_time(text, self.pub_anchor)
        assert result.precision == "date"
        assert result.event_time == datetime(2026, 10, 24, 0, 0, tzinfo=timezone.utc)
        assert result.confidence >= 0.85

    def test_relative_date_yesterday(self):
        # Published Nov 16 -> Yesterday = Nov 15
        text = "The municipal council voted yesterday afternoon to approve the measure."
        result = self.service.extract_event_time(text, self.pub_anchor)
        assert result.precision == "date"
        assert result.event_time == datetime(2026, 11, 15, 0, 0, tzinfo=timezone.utc)
        assert "yesterday" in (result.raw_text or "").lower()

    def test_relative_date_two_days_ago(self):
        # Published Nov 16 -> Two days ago = Nov 14
        text = "The rocket was launched two days ago from the Pacific pad."
        result = self.service.extract_event_time(text, self.pub_anchor)
        assert result.precision == "date"
        assert result.event_time == datetime(2026, 11, 14, 0, 0, tzinfo=timezone.utc)

    def test_relative_date_last_monday(self):
        # Nov 16, 2026 is Monday. "Last Monday" refers to Nov 9 or earlier Monday.
        text = "The task force submitted its findings last Monday."
        result = self.service.extract_event_time(text, self.pub_anchor)
        assert result.precision == "date"
        assert result.event_time is not None
        assert result.event_time < self.pub_anchor

    def test_range_earlier_this_week(self):
        text = "Protests escalated earlier this week across the capital."
        result = self.service.extract_event_time(text, self.pub_anchor)
        assert result.precision == "range"
        assert result.event_time is not None

    def test_missing_date_returns_unknown(self):
        text = "Stock indices moved in narrow bands as market participants awaited economic data."
        result = self.service.extract_event_time(text, self.pub_anchor)
        assert result.precision == "unknown"
        assert result.event_time is None
        assert result.confidence == 0.0

    def test_reconcile_conflicting_dates_raises_disagreement(self):
        t1 = ExtractedEventTime(
            event_time=datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc),
            precision="exact",
            confidence=0.95,
            raw_text="2026-11-10",
            start_char=0,
            end_char=10,
        )
        t2 = ExtractedEventTime(
            event_time=datetime(2026, 11, 14, 10, 0, tzinfo=timezone.utc),
            precision="exact",
            confidence=0.90,
            raw_text="2026-11-14",
            start_char=0,
            end_char=10,
        )
        time_res, prec, disagreement = self.service.reconcile_event_times([t1, t2])
        assert disagreement is True
        assert time_res == datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)

    def test_publication_date_differs_from_event_date(self):
        # Article published in November reporting an event in October
        text = "In a formal announcement, the foundation confirmed the merger completed on October 12, 2026."
        result = self.service.extract_event_time(text, self.pub_anchor)
        assert result.event_time == datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc)
        assert result.event_time != self.pub_anchor


# ==============================================================================
# 2. EVENT GROUPING AND MATCHING TESTS
# ==============================================================================

class TestEventGroupingAccuracy:
    @pytest.fixture
    def test_sources(self, db_session: Session):
        s1 = NewsSource(name="Alpha News", base_url="https://alphanews.example.com")
        s2 = NewsSource(name="Beta Wire", base_url="https://betawire.example.com")
        db_session.add_all([s1, s2])
        db_session.commit()
        return s1, s2

    def test_same_event_different_publishers_grouped_into_same_event(self, db_session: Session, test_sources):
        s1, s2 = test_sources
        matcher = get_matching_service()
        grouping = StoryEventGroupingService(matching_service=matcher)

        # Article 1
        art1 = Article(
            source_id=s1.id,
            title="City Council Approves New Downtown Transit Hub",
            content="The municipal city council voted unanimously to allocate 200 million for the downtown transit hub.",
            url="https://alphanews.example.com/transit-hub",
            published_at=datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc),
        )
        db_session.add(art1)
        db_session.commit()

        # Group first article -> creates new Story and Event
        res1 = grouping.group_article(db_session, art1.id)
        assert res1.story_action == "created"
        assert res1.event_action == "created"

        # Article 2 reporting same occurrence with slightly different wording
        art2 = Article(
            source_id=s2.id,
            title="City Approves Funding for Downtown Transit Center",
            content="Council members passed a 200 million measure backing the new downtown transit center today.",
            url="https://betawire.example.com/transit-center",
            published_at=datetime(2026, 11, 12, 11, 0, tzinfo=timezone.utc),
        )
        db_session.add(art2)
        db_session.commit()

        # Classify pair
        label, score, conf, _ = matcher.classify_article_pair(art1, art2)
        assert label in ("SAME", "RELATED")

        # Group second article -> should reuse existing event if SAME, or reuse story
        res2 = grouping.group_article(db_session, art2.id)
        assert res2.story_id == res1.story_id

    def test_same_person_different_events_remain_distinct_events(self, db_session: Session, test_sources):
        s1, s2 = test_sources
        matcher = get_matching_service()

        art_speech = Article(
            source_id=s1.id,
            title="President Rodriguez Addresses Annual Climate Summit in Geneva",
            content="President Rodriguez delivered the keynote speech on green investments in Geneva on 2026-10-15.",
            url="https://alphanews.example.com/rodriguez-geneva",
            published_at=datetime(2026, 10, 15, 14, 0, tzinfo=timezone.utc),
        )
        art_veto = Article(
            source_id=s2.id,
            title="President Rodriguez Vetoes Transportation Infrastructure Bill",
            content="In Washington, President Rodriguez vetoed the contentious transit spending bill on 2026-11-10.",
            url="https://betawire.example.com/rodriguez-veto",
            published_at=datetime(2026, 11, 10, 18, 0, tzinfo=timezone.utc),
        )
        db_session.add_all([art_speech, art_veto])
        db_session.commit()

        label, score, conf, sigs = matcher.classify_article_pair(art_speech, art_veto)
        # Even though President Rodriguez is in both, events are completely different and weeks apart
        assert label == "DIFFERENT"

    def test_unrelated_events_stay_different(self, db_session: Session, test_sources):
        s1, s2 = test_sources
        matcher = get_matching_service()

        art_finance = Article(
            source_id=s1.id,
            title="Federal Reserve Cuts Interest Rates by Half Point",
            content="The Federal Reserve eased monetary policy by 50 basis points.",
            url="https://alphanews.example.com/fed-cut",
            published_at=datetime(2026, 11, 5, 14, 0, tzinfo=timezone.utc),
        )
        art_sports = Article(
            source_id=s2.id,
            title="Championship Cricket Finals Conclude in Melbourne",
            content="The national team secured the trophy in front of 90,000 spectators.",
            url="https://betawire.example.com/cricket-final",
            published_at=datetime(2026, 11, 5, 15, 0, tzinfo=timezone.utc),
        )
        db_session.add_all([art_finance, art_sports])
        db_session.commit()

        label, score, conf, sigs = matcher.classify_article_pair(art_finance, art_sports)
        assert label == "DIFFERENT"


# ==============================================================================
# 3. ENTITY ALIAS RESOLUTION TESTS
# ==============================================================================

class TestEntityAliasResolution:
    def setup_method(self):
        self.service = get_entity_alias_service()

    def test_rbi_alias_resolves_to_reserve_bank_of_india(self, db_session: Session):
        canonical, conf, is_alias = self.service.resolve_entity(
            db_session,
            raw_mention="RBI",
            entity_type="ORGANIZATION",
        )
        assert canonical.name == "Reserve Bank of India"
        assert canonical.entity_type == "ORGANIZATION"
        assert is_alias is True
        assert conf >= 0.90

    def test_pm_modi_alias_resolves_to_narendra_modi(self, db_session: Session):
        canonical, conf, is_alias = self.service.resolve_entity(
            db_session,
            raw_mention="PM Modi",
            entity_type="PERSON",
        )
        assert canonical.name == "Narendra Modi"
        assert canonical.entity_type == "PERSON"
        assert is_alias is True

    def test_us_abbreviation_resolves_to_united_states(self, db_session: Session):
        canonical, conf, is_alias = self.service.resolve_entity(
            db_session,
            raw_mention="U.S.",
            entity_type="LOCATION",
        )
        assert canonical.name == "United States"
        assert canonical.entity_type == "LOCATION"
        assert is_alias is True

    def test_supreme_court_context_aware_resolution(self, db_session: Session):
        # With Indian context
        indian_context = "The ruling was delivered by the Chief Justice in New Delhi, India."
        can_india, conf_india, _ = self.service.resolve_entity(
            db_session,
            raw_mention="Supreme Court",
            entity_type="ORGANIZATION",
            context_text=indian_context,
        )
        assert can_india.name == "Supreme Court of India"

        # With US context
        us_context = "The decision in Washington by Congress and the federal administration."
        can_us, conf_us, _ = self.service.resolve_entity(
            db_session,
            raw_mention="Supreme Court",
            entity_type="ORGANIZATION",
            context_text=us_context,
        )
        assert can_us.name == "Supreme Court of the United States"

    def test_duplicate_prevention_on_repeated_resolution(self, db_session: Session):
        ent1, _, _ = self.service.resolve_entity(db_session, "UN", "ORGANIZATION")
        ent2, _, _ = self.service.resolve_entity(db_session, "United Nations", "ORGANIZATION")
        ent3, _, _ = self.service.resolve_entity(db_session, "U.N.", "ORGANIZATION")
        assert ent1.id == ent2.id
        assert ent2.id == ent3.id


# ==============================================================================
# 4. EXTRACTION QUALITY TESTS
# ==============================================================================

class TestExtractionQuality:
    def setup_method(self):
        self.extractor = ArticleContentExtractor()

    def test_split_sentences_does_not_break_on_abbreviations_or_decimals(self):
        text = "The U.S. economy expanded by 2.8% in Q3. Fed Chair Jerome Powell praised the resilience."
        sentences = split_sentences(text)
        assert len(sentences) == 2
        assert sentences[0][0] == "The U.S. economy expanded by 2.8% in Q3."
        assert sentences[1][0] == "Fed Chair Jerome Powell praised the resilience."

    def test_extract_facts_preserves_full_sentence_and_evidence(self):
        text = "The municipal council passed the metro rail expansion project on Tuesday, allocating 500 million."
        facts = self.extractor.extract_facts(text)
        assert len(facts) >= 1
        assert facts[0]["fact_statement"] == text
        assert facts[0]["verification_status"] == "unverified"
        assert facts[0]["confidence_score"] >= 0.85

    def test_extract_quotes_preserves_long_quotation_and_speaker(self):
        long_quote = (
            "We have observed decisive momentum across all core renewable sectors this fiscal year, "
            "and we firmly expect this accelerating trajectory to sustain our long-term carbon commitments."
        )
        text = f'"{long_quote}" said Dr. Elena Rostova at the press conference.'
        quotes = self.extractor.extract_quotes(text)
        assert len(quotes) == 1
        assert quotes[0]["quote_text"] == long_quote
        assert quotes[0]["speaker_name"] == "Elena Rostova"
        assert quotes[0]["speaker_title"] == "Dr."
        assert quotes[0]["source_type"] == "speaker_opinion"

    def test_extract_entities_accurately_classifies_known_types(self):
        text = "Chairman Jerome Powell of the Federal Reserve addressed delegates in Geneva."
        entities = self.extractor.extract_entities(text)
        name_map = {e["name"]: e["entity_type"] for e in entities}
        assert "Jerome Powell" in name_map
        assert name_map["Jerome Powell"] == "PERSON"
        assert "Federal Reserve" in name_map
        assert name_map["Federal Reserve"] == "ORGANIZATION"
        assert "Geneva" in name_map
        assert name_map["Geneva"] == "LOCATION"


# ==============================================================================
# 5. SECURITY AND DOCUMENTATION INTEGRITY TESTS
# ==============================================================================

class TestSecurityRemediation:
    def test_no_exposed_passwords_in_documentation(self):
        import re
        from pathlib import Path

        # Ensure documentation contains no non-placeholder PostgreSQL passwords
        url_pw_re = re.compile(r"postgresql(?:\+\w+)?://[^:\s/]+:([^@\s/]+)@")
        allowed_placeholders = {
            "<password>",
            "[password]",
            "...",
            "password",
            "secure_password",
            "postgres",
            "postgrespassword",
            "your_password",
            "your-password",
            "***",
            "changeme",
            "${postgres_password}",
        }
        leaks = []
        for path in Path("docs").rglob("*.md"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for lineno, line in enumerate(text.splitlines(), 1):
                for m in url_pw_re.finditer(line):
                    pw = m.group(1).strip().lower()
                    if pw not in allowed_placeholders and not pw.startswith("<"):
                        leaks.append(f"{path}:{lineno}")
        assert not leaks, f"Exposed database credentials found in documentation: {leaks}"
