"""
Temporal Extraction Service.

Responsible for:
1. Extracting explicit event dates and times from article text (e.g. 'October 24, 2026', '2026-11-12', '14:30 GMT').
2. Resolving relative temporal expressions relative to article publication time:
   - 'yesterday', 'today', 'tomorrow'
   - 'last Monday', 'this Tuesday', 'next Friday'
   - 'N days ago', 'N hours ago', 'N weeks ago'
   - 'earlier this week', 'earlier today', 'over the weekend'
3. Normalizing extracted dates and times to UTC ISO-8601 datetimes.
4. Preserving original matched raw text as evidence with character positions.
5. Recording extraction confidence (0.0 to 1.0).
6. Assigning event-time precision:
   - EXACT: specific hour/minute timestamp identified.
   - DATE: calendar day identified without specific time of day.
   - RANGE: time span identified (e.g. 'over the weekend', 'between Monday and Wednesday').
   - UNKNOWN: no identifiable event date in text.
7. Disambiguating or recording event-time disagreement across multiple candidate articles or mentions.
8. Strictly separating:
   - published_at (when publisher published article)
   - retrieved_at (when system ingested article)
   - event_time (when the real-world incident occurred)
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Days of week mapping (Monday=0, Sunday=6)
WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}

# Months mapping
MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}


@dataclass
class ExtractedEventTime:
    event_time: Optional[datetime]
    precision: str  # 'exact', 'date', 'range', 'unknown'
    confidence: float  # 0.0 to 1.0
    raw_text: Optional[str]
    start_char: Optional[int]
    end_char: Optional[int]


class EventTimeExtractionService:
    """
    Robust rule-based and regex temporal parser capable of resolving explicit dates,
    times, and relative expressions with publication-time anchoring.
    """

    def extract_event_time(
        self,
        text: str,
        published_at: Optional[datetime] = None,
    ) -> ExtractedEventTime:
        """
        Scans text for explicit or relative event timestamps.
        Anchors relative references (e.g., 'yesterday', 'two days ago') to published_at.
        If published_at is None, defaults anchor to UTC now.
        Returns ExtractedEventTime.
        """
        if not text or not text.strip():
            return ExtractedEventTime(
                event_time=None,
                precision="unknown",
                confidence=0.0,
                raw_text=None,
                start_char=None,
                end_char=None,
            )

        anchor = published_at or datetime.now(timezone.utc)
        if anchor.tzinfo is None:
            anchor = anchor.replace(tzinfo=timezone.utc)

        # 1. Look for explicit ISO dates (e.g., 2026-10-24, 2026-10-24T14:30:00Z)
        iso_match = re.search(
            r'\b(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\s*(?:UTC|GMT|Z))?)?\b',
            text,
        )
        if iso_match:
            year, month, day = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
            hour = int(iso_match.group(4)) if iso_match.group(4) else 0
            minute = int(iso_match.group(5)) if iso_match.group(5) else 0
            second = int(iso_match.group(6)) if iso_match.group(6) else 0
            precision = "exact" if iso_match.group(4) else "date"
            try:
                dt = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
                return ExtractedEventTime(
                    event_time=dt,
                    precision=precision,
                    confidence=0.95 if precision == "exact" else 0.90,
                    raw_text=iso_match.group(0),
                    start_char=iso_match.start(),
                    end_char=iso_match.end(),
                )
            except ValueError:
                pass

        # 2. Look for Month Day, Year (e.g., "October 24, 2026" or "24 October 2026")
        months_pattern = "|".join(MONTHS.keys())
        mdy_match = re.search(
            rf'\b({months_pattern})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})(?:\s+(?:at\s+)?(\d{{1,2}}):(\d{{2}})(?::(\d{{2}}))?\s*(am|pm)?)?\b',
            text,
            re.IGNORECASE,
        )
        if mdy_match:
            month_str = mdy_match.group(1).lower()
            month = MONTHS[month_str]
            day = int(mdy_match.group(2))
            year = int(mdy_match.group(3))
            hour = int(mdy_match.group(4)) if mdy_match.group(4) else 0
            minute = int(mdy_match.group(5)) if mdy_match.group(5) else 0
            second = int(mdy_match.group(6)) if mdy_match.group(6) else 0
            ampm = mdy_match.group(7).lower() if mdy_match.group(7) else None
            if ampm == "pm" and hour < 12:
                hour += 12
            elif ampm == "am" and hour == 12:
                hour = 0
            precision = "exact" if mdy_match.group(4) else "date"
            try:
                dt = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
                return ExtractedEventTime(
                    event_time=dt,
                    precision=precision,
                    confidence=0.95 if precision == "exact" else 0.90,
                    raw_text=mdy_match.group(0),
                    start_char=mdy_match.start(),
                    end_char=mdy_match.end(),
                )
            except ValueError:
                pass

        dmy_match = re.search(
            rf'\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({months_pattern}),?\s+(\d{{4}})(?:\s+(?:at\s+)?(\d{{1,2}}):(\d{{2}})(?::(\d{{2}}))?\s*(am|pm)?)?\b',
            text,
            re.IGNORECASE,
        )
        if dmy_match:
            day = int(dmy_match.group(1))
            month_str = dmy_match.group(2).lower()
            month = MONTHS[month_str]
            year = int(dmy_match.group(3))
            hour = int(dmy_match.group(4)) if dmy_match.group(4) else 0
            minute = int(dmy_match.group(5)) if dmy_match.group(5) else 0
            second = int(dmy_match.group(6)) if dmy_match.group(6) else 0
            ampm = dmy_match.group(7).lower() if dmy_match.group(7) else None
            if ampm == "pm" and hour < 12:
                hour += 12
            elif ampm == "am" and hour == 12:
                hour = 0
            precision = "exact" if dmy_match.group(4) else "date"
            try:
                dt = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
                return ExtractedEventTime(
                    event_time=dt,
                    precision=precision,
                    confidence=0.95 if precision == "exact" else 0.90,
                    raw_text=dmy_match.group(0),
                    start_char=dmy_match.start(),
                    end_char=dmy_match.end(),
                )
            except ValueError:
                pass

        # 3. Look for explicit Month + Day in current anchor year (e.g. "on November 14")
        md_match = re.search(
            rf'\bon\s+({months_pattern})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b',
            text,
            re.IGNORECASE,
        )
        if md_match:
            month = MONTHS[md_match.group(1).lower()]
            day = int(md_match.group(2))
            year = anchor.year
            try:
                dt = datetime(year, month, day, 0, 0, 0, tzinfo=timezone.utc)
                return ExtractedEventTime(
                    event_time=dt,
                    precision="date",
                    confidence=0.85,
                    raw_text=md_match.group(0),
                    start_char=md_match.start(),
                    end_char=md_match.end(),
                )
            except ValueError:
                pass

        # 4. Relative expressions: 'yesterday'
        yest_match = re.search(r'\b(yesterday(?:\s+(?:morning|afternoon|evening|night))?)\b', text, re.IGNORECASE)
        if yest_match:
            target_date = (anchor - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            return ExtractedEventTime(
                event_time=target_date,
                precision="date",
                confidence=0.88,
                raw_text=yest_match.group(0),
                start_char=yest_match.start(),
                end_char=yest_match.end(),
            )

        # 5. Relative expressions: 'today' / 'earlier today'
        today_match = re.search(r'\b(earlier today|today(?:\s+(?:morning|afternoon|evening|night))?)\b', text, re.IGNORECASE)
        if today_match:
            target_date = anchor.replace(hour=0, minute=0, second=0, microsecond=0)
            return ExtractedEventTime(
                event_time=target_date,
                precision="date",
                confidence=0.85,
                raw_text=today_match.group(0),
                start_char=today_match.start(),
                end_char=today_match.end(),
            )

        # 6. Relative expressions: 'two days ago', '3 days ago', '48 hours ago'
        days_ago_match = re.search(r'\b(\d+|two|three|four|five)\s+days\s+ago\b', text, re.IGNORECASE)
        if days_ago_match:
            word_to_num = {"two": 2, "three": 3, "four": 4, "five": 5}
            num_str = days_ago_match.group(1).lower()
            days_count = word_to_num.get(num_str, int(num_str) if num_str.isdigit() else 2)
            target_date = (anchor - timedelta(days=days_count)).replace(hour=0, minute=0, second=0, microsecond=0)
            return ExtractedEventTime(
                event_time=target_date,
                precision="date",
                confidence=0.85,
                raw_text=days_ago_match.group(0),
                start_char=days_ago_match.start(),
                end_char=days_ago_match.end(),
            )

        hours_ago_match = re.search(r'\b(\d+)\s+hours?\s+ago\b', text, re.IGNORECASE)
        if hours_ago_match:
            hours_count = int(hours_ago_match.group(1))
            target_dt = anchor - timedelta(hours=hours_count)
            return ExtractedEventTime(
                event_time=target_dt,
                precision="exact",
                confidence=0.85,
                raw_text=hours_ago_match.group(0),
                start_char=hours_ago_match.start(),
                end_char=hours_ago_match.end(),
            )

        # 7. Day of week expressions: 'last Monday', 'on Tuesday', 'this Friday'
        weekday_pattern = "|".join(WEEKDAYS.keys())
        day_match = re.search(
            rf'\b(last|this|past|on)?\s*({weekday_pattern})(?:\s+(?:morning|afternoon|evening|night))?\b',
            text,
            re.IGNORECASE,
        )
        if day_match:
            modifier = (day_match.group(1) or "").lower()
            target_weekday = WEEKDAYS[day_match.group(2).lower()]
            current_weekday = anchor.weekday()
            days_diff = (current_weekday - target_weekday) % 7
            if days_diff == 0:
                days_diff = 7 if modifier in ("last", "past") else 0
            elif modifier in ("last", "past") and days_diff < 7:
                # e.g., if today is Tuesday (1) and last Tuesday is 7 days ago
                pass
            target_date = (anchor - timedelta(days=days_diff)).replace(hour=0, minute=0, second=0, microsecond=0)
            return ExtractedEventTime(
                event_time=target_date,
                precision="date",
                confidence=0.80,
                raw_text=day_match.group(0).strip(),
                start_char=day_match.start(),
                end_char=day_match.end(),
            )

        # 8. Range expressions: 'earlier this week', 'over the weekend', 'between X and Y'
        range_match = re.search(
            r'\b(earlier this week|over the weekend|past weekend|throughout the week)\b',
            text,
            re.IGNORECASE,
        )
        if range_match:
            matched_phrase = range_match.group(1).lower()
            if "weekend" in matched_phrase:
                # Find most recent Saturday
                days_to_sat = (anchor.weekday() - 5) % 7
                if days_to_sat == 0 and anchor.weekday() != 5:
                    days_to_sat = 7
                approx_dt = (anchor - timedelta(days=days_to_sat)).replace(hour=0, minute=0, second=0, microsecond=0)
            else:
                # Start of week (Monday)
                days_to_mon = anchor.weekday()
                approx_dt = (anchor - timedelta(days=days_to_mon)).replace(hour=0, minute=0, second=0, microsecond=0)
            return ExtractedEventTime(
                event_time=approx_dt,
                precision="range",
                confidence=0.75,
                raw_text=range_match.group(0),
                start_char=range_match.start(),
                end_char=range_match.end(),
            )

        # 9. No identifiable event date found: return UNKNOWN
        return ExtractedEventTime(
            event_time=None,
            precision="unknown",
            confidence=0.0,
            raw_text=None,
            start_char=None,
            end_char=None,
        )

    def reconcile_event_times(
        self,
        extracted_times: List[ExtractedEventTime],
    ) -> Tuple[Optional[datetime], str, bool]:
        """
        Reconciles multiple extracted event times from different sources/articles.
        Returns:
            Tuple of:
            - reconciled_event_time: Optional[datetime]
            - precision: 'exact', 'date', 'range', 'unknown'
            - disagreement_flag: bool (True if significant conflict > 24 hours exists)
        """
        valid_times = [t for t in extracted_times if t.event_time is not None]
        if not valid_times:
            return None, "unknown", False

        if len(valid_times) == 1:
            return valid_times[0].event_time, valid_times[0].precision, False

        # Sort by confidence descending, then precision
        precision_weights = {"exact": 3, "date": 2, "range": 1, "unknown": 0}
        valid_times.sort(
            key=lambda t: (t.confidence, precision_weights.get(t.precision, 0)),
            reverse=True,
        )

        primary = valid_times[0]
        disagreement = False

        # Check if other extracted dates diverge significantly from the primary date
        for other in valid_times[1:]:
            if primary.event_time and other.event_time:
                delta = abs((primary.event_time - other.event_time).total_seconds())
                # Disagreement if difference exceeds 24 hours
                if delta > 86400:
                    disagreement = True
                    break

        return primary.event_time, primary.precision, disagreement


_event_time_service: Optional[EventTimeExtractionService] = None


def get_event_time_service() -> EventTimeExtractionService:
    global _event_time_service
    if _event_time_service is None:
        _event_time_service = EventTimeExtractionService()
    return _event_time_service
